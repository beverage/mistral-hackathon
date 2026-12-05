"""Everything a model can call: three functions. None of them approves,
rejects or executes; that is a person's job (hack/decide.py).

The MCP server (hack/server.py) and the Mistral loop (hack/agent.py) both wrap
these, so there is one implementation of each tool.

Every call is traced (hack/tracing.py): one observation per tool call, and
inside get_forecast a span for the forecast itself.
"""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from langfuse import get_client

from hack import battery, catalogue, store, tracing
from hack.clickhouse import rows
from hack.forecast import last_reading

# hack.price_forecast is imported where it is used, not here: it imports hack.backtest for its error table,
# and hack.backtest imports this module, directly and through the agent.

STEP_S = 900  # seconds between readings
CONTEXT = 4096  # readings of history the forecast model is given
CASES = ("median", "low", "high")  # the three euro figures of an action: battery.forecast_values says how each is made


@tracing.tool
def get_forecast(series: str, day: date) -> dict:
    """What each action of the battery's list is forecast to earn on the delivery day `day`, in euros: a
    median, a low and a high case, with the cheapest and the dearest hours of the median price forecast.

    That is what a model is shown. It is stored, with every quarter-hour of the price forecast beside it
    (`steps`, which the model does not get), so a later proposal can be checked against it and the console
    can draw the band."""
    from hack import price_forecast

    asof = price_forecast.asof_for(day)
    try:
        newest = last_reading(series, asof)
    except LookupError as error:
        return {"error": str(error)}
    if newest["ts"] != f"{asof:%Y-%m-%d %H:%M:%S}":  # a forecast from older prices would still be labelled `day`
        return {"error": f"{series} has no price for the evening before {day}: "
                         f"the newest before that day is at {newest['ts']} UTC"}
    try:
        steps, made_by = day_steps(series, day)
    except ValueError as error:  # not a price series
        return {"error": str(error)}
    except RuntimeError as error:  # not stored, and it could not be made
        if not can_forecast():
            return {"error": f"no forecast for {day} is stored here, and this database cannot make one"}
        return {"error": f"the forecast for {day} could not be made: {str(error)[:200]}"}
    model = battery.load()
    euros = battery.forecast_values(model, day, steps)
    shown = {
        "day": f"{day:%Y-%m-%d}",
        "series": series,
        "actions": [{"id": action["id"], "description": action["description"], **euros[action["id"]]}
                    for action in model["action"]],
        "summary": day_summary(steps, model["battery"]),
        "steps": [{"ts": f"{step['ts']:%Y-%m-%d %H:%M:%S}", **{q: step[q] for q in ("median", "q10", "q90")}}
                  for step in steps],
    }
    forecast_id = store.save_forecast(series, f"{asof:%Y-%m-%d %H:%M:%S}", len(steps), shown, model=made_by)
    return {"forecast_id": forecast_id, **{key: value for key, value in shown.items() if key != "steps"}}


def day_steps(series: str, day: date) -> tuple[list[dict], str]:
    """The price forecast of the delivery day, one row per quarter-hour, and the model that made it, as a span
    in the current trace.

    price_forecast makes it in SQL, or reads the one stored before: it is SQL, so no SDK would trace it. A
    stored one may have been made outside ClickHouse and loaded (price_forecast.load_local), so the model is
    read from the rows and not assumed."""
    from hack import price_forecast

    asof = price_forecast.asof_for(day)
    with get_client().start_as_current_observation(
            name="timestral-forecast", as_type="span",
            input={"series": series, "day": f"{day:%Y-%m-%d}", "asof": f"{asof:%Y-%m-%d %H:%M:%S}"},
            metadata={"read_from": f"{price_forecast.DATABASE}.forecast_steps"},
    ) as span:
        steps = price_forecast.steps_for(day, series)
        made_by = steps_model(series, day)
        medians = [step["median"] for step in steps]
        span.update(output={"model": made_by, "steps": len(steps), "first_ts": f"{steps[0]['ts']:%Y-%m-%d %H:%M:%S}",
                            "last_ts": f"{steps[-1]['ts']:%Y-%m-%d %H:%M:%S}",
                            "median_min": min(medians), "median_max": max(medians)})
    return steps, made_by


def can_forecast() -> bool:
    """Whether this ClickHouse can make a forecast: the remote one has no aiForecast and only reads stored ones."""
    return bool(rows("SELECT 1 FROM system.functions WHERE name = 'aiForecastMultivariate'"))


def newest_stored_day(series: str, latest: date) -> date | None:
    """The newest delivery day, `latest` or earlier, whose price forecast is stored. None when there is none."""
    from hack import price_forecast

    params = {"steps_db": price_forecast.DATABASE, "series": series,
              "asof": f"{price_forecast.asof_for(latest):%Y-%m-%d %H:%M:%S}"}
    if not rows("SELECT 1 FROM system.tables WHERE database = {steps_db:String} AND name = 'forecast_steps'", params):
        return None
    found = rows("SELECT toString(asof) AS newest FROM {steps_db:Identifier}.forecast_steps WHERE arm = 'prices_only' "
                 "AND series = {series:String} AND asof <= {asof:DateTime('UTC')} ORDER BY asof DESC LIMIT 1", params)
    if not found:
        return None
    first_step = datetime.fromisoformat(found[0]["newest"]).replace(tzinfo=timezone.utc) + timedelta(seconds=STEP_S)
    return first_step.astimezone(price_forecast.BERLIN).date()


def steps_model(series: str, day: date) -> str:
    """The model that made the stored price forecast of the delivery day, as its rows say. "" when none is
    stored; two names when the day was stored by two."""
    from hack import price_forecast

    found = rows("SELECT DISTINCT model FROM {steps_db:Identifier}.forecast_steps WHERE arm = 'prices_only' "
                 "AND series = {series:String} AND asof = {asof:DateTime('UTC')} ORDER BY model",
                 {"steps_db": price_forecast.DATABASE, "series": series,
                  "asof": f"{price_forecast.asof_for(day):%Y-%m-%d %H:%M:%S}"})
    return ", ".join(row["model"] for row in found)


def day_summary(steps: list[dict], cfg: dict) -> dict:
    """The cheapest and the dearest stretch of the median forecast, each as long as one of the battery's
    windows, on the battery's clock: what a model is told of the day's shape, in place of its 96 rows.
    The earliest on a tie."""
    length, zone = battery.window_steps(cfg), ZoneInfo(cfg["zone"])
    means = [sum(step["median"] for step in steps[n:n + length]) / length for n in range(len(steps) - length + 1)]

    def stretch(first: int) -> dict:
        opens, closes = (at.replace(tzinfo=timezone.utc).astimezone(zone)
                         for at in (steps[first]["ts"], steps[first]["ts"] + length * timedelta(seconds=STEP_S)))
        return {"from": f"{opens:%H:%M}", "to": f"{closes:%H:%M}", "mean_eur_per_mwh": round(means[first], 2)}

    return {"clock": cfg["zone"], "hours": length * STEP_S / 3600,
            "cheapest": stretch(means.index(min(means))), "dearest": stretch(means.index(max(means)))}


def figure_problems(figures, shown: dict) -> list[str]:
    """Why the cited figures are not acceptable. Every figure is an action's euros in one case, and must be
    one the model was shown, to the cent."""
    if not isinstance(figures, list) or not figures:
        return ["forecast_figures needs at least one figure"]
    seen = {(action["id"], case): action[case] for action in shown["actions"] for case in CASES}
    problems = []
    for figure in figures:
        key = (figure.get("action_id"), figure.get("case")) if isinstance(figure, dict) else None
        if key not in seen:
            problems.append(f"{figure} is not an action and a case ({', '.join(CASES)}) that get_forecast returned")
        elif isinstance(figure.get("value"), bool) or not isinstance(figure.get("value"), (int, float)) \
                or round(abs(figure["value"] - seen[key]), 2) >= 0.01:
            problems.append(f"{figure}: get_forecast returned {seen[key]}")
    return problems


@tracing.tool
def propose_action(forecast_id: str, action_id: str, reason: str, forecast_figures: list,
                   proposed_by: str) -> dict:
    """Store one proposal as pending, if it is well formed. It changes nothing else.

    The row keeps the id of the Langfuse trace this call is part of, so the
    person's decision can be attached to that trace later."""
    forecast = store.get_forecast(forecast_id)
    if forecast is None:
        return {"error": "invalid proposal", "problems": [f"no forecast {forecast_id}: call get_forecast first"]}
    if "actions" not in forecast["shown"]:  # stored before the battery: a level forecast, with no euros to cite
        return {"error": "invalid proposal",
                "problems": [f"forecast {forecast_id} is not a delivery day's: call get_forecast again"]}
    problems = []
    if action_id not in catalogue.actions():
        problems.append(f"action_id must be one of {list(catalogue.actions())}")
    if not str(reason or "").strip():
        problems.append("reason is empty")
    problems += figure_problems(forecast_figures, forecast["shown"])
    if problems:
        return {"error": "invalid proposal", "problems": problems}
    proposal_id = store.propose(forecast_id, forecast["series"], forecast["asof"], action_id, reason.strip(),
                                forecast_figures, proposed_by, tracing.current_trace_id())
    return {"proposal_id": proposal_id, "status": "pending",
            "note": "Stored. A person must approve or reject it; nothing happens until then."}


@tracing.tool
def get_proposal(proposal_id: str) -> dict:
    """A proposal with its status: pending, approved, rejected or executed."""
    try:
        return store.get_proposal(proposal_id)
    except LookupError as error:
        return {"error": str(error)}
