"""The approval console: the page the battery's operator decides on.

    HACK_DB=hack_console uv run python -m hack.console --seed   # two made-up proposals, one of them flagged
    HACK_DB=hack_console uv run python -m hack.console          # serve on http://127.0.0.1:8770

The second surface of the demo: LibreChat is where a question is asked, this page is where the decision is
made. It makes the same five calls into the store as hack/decide.py and nothing more -- pending,
get_proposal, decide, execute, record_decision -- and holds no SQL of its own.

It is not a tool on the MCP server and adds no route a model can reach: only a person's request reaches the
decision route, and the name typed into the field is the record of who decided. No sign-in: the server binds
to 127.0.0.1 alone.
"""
import argparse
import json
import os
import sys
import urllib.error
from datetime import date, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from starlette.applications import Starlette
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from hack import battery, store, tracing

PAGE = Path(__file__).resolve().parent / "console.html"
BRAND = Path(__file__).resolve().parent.parent / "brand"
PORT = int(os.environ.get("HACK_CONSOLE_PORT", "8770"))
STEP_S = 900  # seconds between forecast steps, as in hack/tools.py

# A store that will not answer is the operator's problem, not a crash: the page says nothing was decided.
# RuntimeError is what hack/clickhouse.py raises when ClickHouse refuses a statement, a missing database included.
UNREACHABLE = (OSError, urllib.error.URLError, TimeoutError, RuntimeError)


class Json(JSONResponse):
    """ClickHouse hands some columns back as datetimes; they go out as text."""

    def render(self, content) -> bytes:
        return json.dumps(content, default=str).encode()


def windows_of(action_id: str, day: date, model: dict) -> dict:
    """The charge and discharge windows of an action, each as the first and the last instant to shade, UTC.

    From config/battery.toml through battery.window, never from the description's text. `hold` has none.
    """
    found = next((a for a in model["action"] if a["id"] == action_id), None)
    if not found:
        return {}
    shaded = {}
    for name in ("charge", "discharge"):
        if found.get(name):
            quarter_hours = battery.window(day, found[name], model["battery"])
            shaded[name] = [f"{quarter_hours[0]:%Y-%m-%d %H:%M:%S}",
                            f"{quarter_hours[-1] + timedelta(seconds=STEP_S):%Y-%m-%d %H:%M:%S}"]
    return shaded


def dressed(proposal: dict) -> dict:
    """A proposal with what the page draws beside it: the forecast it was made on, and its windows."""
    forecast = store.get_forecast(proposal["forecast_id"])
    shown = (forecast or {}).get("shown", {})
    day = shown.get("day")
    windows = {}
    if day and "actions" in shown:  # a proposal from before the battery cites a level forecast: no actions, no windows
        windows = windows_of(proposal["action_id"], date.fromisoformat(day), battery.load())
    return {**proposal, "forecast": shown, "windows": windows,
            "forecast_model": (forecast or {}).get("model") or "",
            "forecast_made_at": (forecast or {}).get("created_at"),
            "trace_url": tracing.trace_url(proposal.get("trace_id") or "")}


async def page(request):
    return FileResponse(PAGE)


async def proposals(request):
    """The pending proposals of a delivery day, newest first: the one a run just made is at the top.

    A database can hold pending proposals from before the battery, made on a level forecast with no actions
    to show. They are left out here, not decided: `hack.decide` still lists them.
    """
    try:
        waiting = [dressed(store.get_proposal(p["proposal_id"])) for p in reversed(store.pending())]
        return Json([p for p in waiting if "actions" in p["forecast"]])
    except UNREACHABLE as error:
        return Json({"error": f"the store is not reachable: {error}"}, status_code=503)


async def proposal(request):
    try:
        return Json(dressed(store.get_proposal(request.path_params["id"])))
    except LookupError as error:
        return Json({"error": str(error)}, status_code=404)
    except UNREACHABLE as error:
        return Json({"error": f"the store is not reachable: {error}"}, status_code=503)


async def decision(request):
    """A person approves or rejects. Decides, executes an approval, then puts the decision on the trace."""
    proposal_id = request.path_params["id"]
    try:
        body = await request.json()
    except ValueError:
        return Json({"error": "the body must be JSON"}, status_code=400)
    verdict, decided_by = body.get("decision"), (body.get("decided_by") or "")
    if verdict not in ("approved", "rejected"):
        return Json({"error": "decision must be 'approved' or 'rejected'"}, status_code=400)
    if not decided_by.strip():
        return Json({"error": "Your name is needed"}, status_code=400)

    try:
        store.get_proposal(proposal_id)  # 404 before anything is written
    except LookupError as error:
        return Json({"error": str(error)}, status_code=404)
    except UNREACHABLE as error:
        return Json({"error": f"the store is not reachable: {error}"}, status_code=503)

    try:
        store.decide(proposal_id, verdict, decided_by, body.get("note") or "")
    except ValueError as error:  # the name and the verdict were checked above: it is already decided
        return Json({"error": str(error)}, status_code=409)
    except UNREACHABLE as error:
        return Json({"error": f"the store is not reachable: {error}"}, status_code=503)

    try:
        if verdict == "approved":
            store.execute(proposal_id)
        decided = store.get_proposal(proposal_id)
    except UNREACHABLE as error:
        return Json({"error": f"decided, but the dry run did not finish: {error}"}, status_code=503)

    try:
        tracing.record_decision(decided)
    except Exception as error:  # the decision is in the database already: a Langfuse outage must not undo it
        print(f"the decision was not attached to the trace: {error}", file=sys.stderr)
    return Json(dressed(decided))


app = Starlette(routes=[
    Route("/", page),
    Route("/api/proposals", proposals),
    Route("/api/proposals/{id}", proposal),
    Route("/api/proposals/{id}/decision", decision, methods=["POST"]),
    Mount("/brand", StaticFiles(directory=BRAND), name="brand"),
])


# ---------------------------------------------------------------- the made-up proposals

def fake_steps(day: date) -> list[dict]:
    """A delivery day of quarter-hourly prices in the shape day-ahead prices usually have: cheap at night and
    around midday, dear in the morning and in the evening. Made up, so that the page can be built and shown
    before a real forecast exists.

    The steps are seam 1's: one per quarter-hour of the Berlin delivery day, starting at asof + 15 minutes,
    with `ts` a UTC datetime without a zone. The curve is read on the Berlin clock, so the windows of
    config/battery.toml fall where they are meant to.
    """
    from hack import price_forecast

    shape = {0: 42, 3: 28, 6: 61, 8: 96, 10: 74, 12: 41, 13: 33, 15: 52, 17: 88, 19: 124, 21: 95, 24: 42}
    hours = sorted(shape)
    asof, zone = price_forecast.asof_for(day), ZoneInfo(battery.load()["battery"]["zone"])
    steps = []
    for n in range(1, price_forecast.quarter_hours(day) + 1):
        ts = asof + timedelta(seconds=n * STEP_S)
        local = ts.replace(tzinfo=timezone.utc).astimezone(zone)
        hour = local.hour + local.minute / 60
        later = next((h for h in hours if h > hour), hours[-1])
        earlier = max((h for h in hours if h <= hour), default=hours[0])
        share = 0 if later == earlier else (hour - earlier) / (later - earlier)
        median = round(shape[earlier] + share * (shape[later] - shape[earlier]), 2)
        band = 6 + 0.18 * median  # wider where the price is higher, as a quantile forecast's band is
        steps.append({"ts": ts, "median": median, "q10": round(median - band, 2), "q90": round(median + band, 2),
                      "q01": round(median - 2 * band, 2), "q99": round(median + 2 * band, 2)})
    return steps


def seed(day: date) -> list[str]:
    """One forecast, two proposals and two reviews, in seam 3's shape: one the checker agrees with, one flagged.

    The flagged one proposes an action whose low case loses money while its median earns: exactly the case the
    rule raises a concern for.
    """
    from hack import price_forecast

    database = os.environ.get("HACK_DB")
    if not database or database == "hack":
        raise SystemExit("--seed refuses to write to `hack`: set HACK_DB=hack_console first.")

    store.init()
    model = battery.load()
    steps = fake_steps(day)
    euros = battery.forecast_values(model, day, steps)
    asof = price_forecast.asof_for(day)
    shown = {
        "day": f"{day:%Y-%m-%d}",
        "series": "PRICE_DE_LU",
        "actions": [{"id": a["id"], "description": a["description"], **euros[a["id"]]} for a in model["action"]],
        "summary": {"clock": model["battery"]["zone"], "hours": 2.0,
                    "cheapest": {"from": "03:00", "to": "05:00", "mean_eur_per_mwh": 29.1},
                    "dearest": {"from": "19:00", "to": "21:00", "mean_eur_per_mwh": 118.4}},
        "steps": [{"ts": f"{s['ts']:%Y-%m-%d %H:%M:%S}", **{q: s[q] for q in ("median", "q10", "q90")}}
                  for s in steps],
    }
    forecast_id = store.save_forecast("PRICE_DE_LU", f"{asof:%Y-%m-%d %H:%M:%S}", len(steps), shown,
                                      model="made up by hack.console --seed")

    earns = max((a for a in shown["actions"] if a["id"] != "hold"), key=lambda a: a["median"])
    risky = min(shown["actions"], key=lambda a: a["low"])
    made = []
    for action, reason, verdict, note in (
        (earns, f"The cheapest stretch is {shown['summary']['cheapest']['from']} to "
                f"{shown['summary']['cheapest']['to']} and the dearest {shown['summary']['dearest']['from']} to "
                f"{shown['summary']['dearest']['to']}, so charging at night and selling into the evening peak "
                f"earns {earns['median']:,.0f} EUR in the median case.",
         "agree", "The low case still earns: the spread holds at the edges of the band."),
        (risky, f"{risky['description']} It earns {risky['median']:,.0f} EUR in the median case, and it is the "
                f"action of the list whose low case is worst.",
         "concern", f"The low case loses {abs(risky['low']):,.0f} EUR: charging at the high end of the band and "
                    f"selling at the low end turns this action negative."),
    ):
        proposal_id = store.propose(
            forecast_id, "PRICE_DE_LU", f"{asof:%Y-%m-%d %H:%M:%S}", action["id"], reason,
            [{"action_id": action["id"], "case": case, "value": action[case]} for case in ("median", "low", "high")],
            proposed_by="made up by hack.console --seed")
        store.review(proposal_id, "risk_checker", verdict, note)
        made.append(proposal_id)
    return made


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Serve the approval console, or seed a made-up proposal.")
    parser.add_argument("--seed", action="store_true", help="write made-up proposals, then stop")
    parser.add_argument("--day", default="2026-10-15", help="the delivery day of the made-up proposals")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args(argv)

    if args.seed:
        for proposal_id in seed(date.fromisoformat(args.day)):
            print(f"{proposal_id}  pending, delivery day {args.day}")
        return 0

    import uvicorn
    print(f"The console is on http://127.0.0.1:{args.port}  (database {os.environ.get('HACK_DB', 'hack')})")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
