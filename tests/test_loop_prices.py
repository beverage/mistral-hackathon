"""The loop on a delivery day of day-ahead prices: what the planner is shown, what it may cite, and that an
agent run and the MCP server both work from a day.

The price forecast is made up here, so nothing needs the model service or the loaded prices, except the last
test, which skips without them.
"""
import asyncio
import json
from datetime import date, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from hack import agent, battery, clickhouse, decide, price_forecast, server, store, tools

DAY = date(2026, 10, 15)
ACTION = "midday_to_evening"  # charges from 13:00, sells from 19:00: the best of the list on the made-up day
MODEL = battery.load()
HOURLY = {3: 50.0, 4: 50.0, 8: 120.0, 9: 120.0, 13: 20.0, 14: 20.0, 19: 200.0, 20: 200.0}  # local hour -> EUR/MWh


def made_up_steps(day: date, series: str = "PRICE_DE_LU", arm: str = "prices_only") -> list[dict]:
    """In place of price_forecast.steps_for: 80 EUR/MWh all day but for HOURLY, and a band of 15 either side."""
    zone, steps = ZoneInfo(MODEL["battery"]["zone"]), []
    for n, at in enumerate(battery.quarter_hours(day, MODEL["battery"]), start=1):
        median = HOURLY.get(at.replace(tzinfo=timezone.utc).astimezone(zone).hour, 80.0)
        steps.append({"step": n, "ts": at, "median": median, "q10": median - 15, "q90": median + 15,
                      "q01": median - 30, "q99": median + 30})
    return steps


@pytest.fixture
def prices(monkeypatch):
    """A made-up forecast for any day, and a price on the evening before it."""
    monkeypatch.setattr(price_forecast, "steps_for", made_up_steps)
    monkeypatch.setattr(tools, "last_reading",
                        lambda series, asof=None: {"ts": f"{asof:%Y-%m-%d %H:%M:%S}", "value": 80.0})


# --- what the planner is shown ------------------------------------------------

def test_get_forecast_stores_the_day_and_shows_the_model_no_steps(prices):
    answer = tools.get_forecast("TEST_PRICE", DAY)
    assert set(answer) == {"forecast_id", "day", "series", "actions", "summary"}  # not the 96 rows

    stored = store.get_forecast(answer["forecast_id"])
    assert (stored["series"], stored["asof"], stored["horizon"]) == ("TEST_PRICE", "2026-10-14 21:45:00", 96)
    shown = stored["shown"]
    assert (shown["day"], shown["series"]) == ("2026-10-15", "TEST_PRICE")

    euros = battery.forecast_values(MODEL, DAY, made_up_steps(DAY))
    assert shown["actions"] == answer["actions"] == [
        {"id": action["id"], "description": action["description"], **euros[action["id"]]}
        for action in MODEL["action"]]  # the whole list, in file order, each with median, low and high
    assert shown["actions"][0]["id"] == "hold"
    assert euros[ACTION]["low"] < euros[ACTION]["median"] < euros[ACTION]["high"]

    assert len(shown["steps"]) == 96  # every quarter-hour of the day, for the console's band
    assert shown["steps"][0] == {"ts": "2026-10-14 22:00:00", "median": 80.0, "q10": 65.0, "q90": 95.0}


def test_the_summary_is_the_cheapest_and_the_dearest_window_on_the_batterys_clock(prices):
    summary = tools.get_forecast("TEST_PRICE", DAY)["summary"]
    assert summary == {"clock": MODEL["battery"]["zone"], "hours": 2.0,
                       "cheapest": {"from": "13:00", "to": "15:00", "mean_eur_per_mwh": 20.0},
                       "dearest": {"from": "19:00", "to": "21:00", "mean_eur_per_mwh": 200.0}}


def test_a_day_is_refused_when_the_evening_before_has_no_price(prices, monkeypatch):
    monkeypatch.setattr(tools, "last_reading", lambda series, asof=None: {"ts": "2026-10-13 21:45:00", "value": 80.0})
    assert "no price for the evening before 2026-10-15" in tools.get_forecast("TEST_PRICE", DAY)["error"]

    def no_series(series, asof=None):
        raise LookupError(f"no readings for series {series}")

    monkeypatch.setattr(tools, "last_reading", no_series)
    assert tools.get_forecast("TEST_PRICE", DAY) == {"error": "no readings for series TEST_PRICE"}


# --- what the planner may cite ------------------------------------------------

def test_a_copied_figure_is_stored_and_an_invented_one_is_refused(prices):
    answer = tools.get_forecast("TEST_PRICE", DAY)
    best = next(action for action in answer["actions"] if action["id"] == ACTION)
    copied = [{"action_id": ACTION, "case": case, "value": best[case]} for case in tools.CASES]
    stored = tools.propose_action(answer["forecast_id"], ACTION, "a test", copied, "test")
    assert store.get_proposal(stored["proposal_id"])["figures"] == copied

    for invented in (
        [{"action_id": ACTION, "case": "median", "value": best["median"] + 0.01}],  # a cent off
        [{"action_id": ACTION, "case": "low", "value": best["high"]}],  # another case's figure
        [{"action_id": "load_today", "case": "median", "value": 0.0}],  # not an action of the list
        [{"action_id": ACTION, "case": "q10", "value": best["low"]}],  # not a case
        [{"ts": "2026-10-14 22:00:00", "quantile": "median", "value": 80.0}],  # a price: the model saw no rows
        [{"action_id": ACTION, "case": "median", "value": "about 1600"}],
    ):
        refused = tools.propose_action(answer["forecast_id"], ACTION, "a test", invented, "test")
        assert refused["error"] == "invalid proposal" and refused["problems"], invented


def test_a_forecast_from_before_the_battery_cannot_be_proposed_on():
    level = {"last_reading": {"ts": "2026-10-08 03:00:00", "value": 120.0},
             "forecast": [{"ts": "2026-10-08 09:00:00", "median": 118.0, "q10": 110.0, "q90": 125.0}]}
    old = store.save_forecast("KAUB_W", "2026-10-08 03:00:00", 24, level)
    refused = tools.propose_action(old, ACTION, "a test", [{"action_id": ACTION, "case": "median", "value": 1.0}], "t")
    assert refused["error"] == "invalid proposal" and "call get_forecast again" in refused["problems"][0]


def test_the_decide_command_prints_a_euro_figure_and_still_prints_a_level_figure(capsys):
    euros = store.propose("f-none", "TEST_PRICE", "2026-10-14 21:45:00", ACTION, "a test",
                          [{"action_id": ACTION, "case": "low", "value": -29.62}], "test")
    level = store.propose("f-none", "KAUB_W", "2026-10-08 03:00:00", "load_today", "a test",
                          [{"ts": "2026-10-08 09:00:00", "quantile": "q10", "value": 110.0}], "test")
    assert decide.main([euros]) == 0 and decide.main([level]) == 0
    printed = capsys.readouterr().out
    assert f"figure  {ACTION}" in printed and "low" in printed and "-29.62 EUR" in printed
    assert "figure  2026-10-08 09:00:00  q10" in printed


# --- an agent run, without Mistral ----------------------------------------------

class Scripted:
    """A Mistral client that does what the prompt asks: get_forecast, then propose the action with the best
    median case, citing that figure."""

    def __init__(self, note: str = ""):
        self.asked, self.note = [], note  # `note` is its answer as the risk checker, which is asked without tools
        self.chat = SimpleNamespace(complete=self.complete)

    def complete(self, **request):
        self.asked.append(request)
        if "tools" not in request:
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.note))],
                                   usage=SimpleNamespace(prompt_tokens=500, completion_tokens=50))
        last = request["messages"][-1]
        if isinstance(last, dict) and last.get("role") == "tool":
            shown = json.loads(last["content"])
            best = max(shown["actions"], key=lambda action: action["median"])
            name, arguments = "propose_action", {
                "forecast_id": shown["forecast_id"], "action_id": best["id"], "reason": "the best median case",
                "forecast_figures": [{"action_id": best["id"], "case": "median", "value": best["median"]}]}
        else:
            name, arguments = "get_forecast", {}
        call = SimpleNamespace(id=f"call-{len(self.asked)}",
                               function=SimpleNamespace(name=name, arguments=json.dumps(arguments)))
        message = SimpleNamespace(tool_calls=[call], model_dump=lambda exclude_none=True: {"role": "assistant"})
        return SimpleNamespace(choices=[SimpleNamespace(message=message)],
                               usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=100))


def test_an_agent_run_proposes_for_the_delivery_day_it_was_given(prices):
    client = Scripted()
    result = agent.run_agent(client, "TEST_PRICE", DAY, effort="low")
    assert result["error"] is None and result["day"] == "2026-10-15" and result["cost_usd"] > 0
    assert [call["tool"] for call in result["calls"]] == ["get_forecast", "propose_action"]
    assert "Thursday 15 October 2026" in client.asked[0]["messages"][1]["content"]
    get_forecast = client.asked[0]["tools"][0]["function"]
    assert get_forecast["name"] == "get_forecast" and get_forecast["parameters"]["properties"] == {}  # no day to pick

    proposal = store.get_proposal(result["proposal_id"])
    shown = store.get_forecast(proposal["forecast_id"])["shown"]
    assert proposal["status"] == "pending" and proposal["action_id"] == ACTION and shown["day"] == "2026-10-15"
    assert proposal["figures"] == [{"action_id": ACTION, "case": "median",
                                    "value": battery.forecast_values(MODEL, DAY, made_up_steps(DAY))[ACTION]["median"]}]


def test_the_planner_is_given_the_batterys_task_and_nothing_of_the_rhine():
    prompt = agent.system_prompt()
    for action in MODEL["action"]:
        assert f"- {action['id']}: {action['description']}" in prompt
    for word in ("median", "low", "high", "`hold`"):
        assert word in prompt
    for rhine in ("Rhine", "Kaub", "barge", "surcharge", " cm"):
        assert rhine not in prompt, rhine


# --- the risk checker -----------------------------------------------------------

def note_client(content='{"note": "a note"}'):
    """A Mistral client whose one answer is `content`, and which keeps what it was asked."""
    asked = []

    def complete(**request):
        asked.append(request)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
                               usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=100))

    return SimpleNamespace(chat=SimpleNamespace(complete=complete), asked=asked)


def proposal_with_low_case(low: float) -> str:
    """A pending proposal for ACTION on a stored forecast in which ACTION's low case is `low` euros."""
    shown = {"day": "2026-10-15", "series": "TEST_PRICE", "steps": [], "actions": [
        {"id": "hold", "description": "Do nothing.", "median": 0.0, "low": 0.0, "high": 0.0},
        {"id": ACTION, "description": "Charge at midday.", "median": 1220.96, "low": low, "high": 2670.2}]}
    forecast_id = store.save_forecast("TEST_PRICE", "2026-10-14 21:45:00", 96, shown)
    return tools.propose_action(forecast_id, ACTION, "a test",
                                [{"action_id": ACTION, "case": "median", "value": 1220.96}], "test")["proposal_id"]


def test_the_rule_flags_an_action_that_loses_money_in_the_low_case_and_no_other():
    assert agent.risk_verdict({"median": 1220.96, "low": -0.01, "high": 2670.2}) == "concern"
    assert agent.risk_verdict({"median": 0.0, "low": 0.0, "high": 0.0}) == "agree"  # hold is never flagged
    assert agent.risk_verdict({"median": 1220.96, "low": 396.19, "high": 2670.2}) == "agree"


def test_the_rule_decides_the_verdict_and_the_model_only_writes_the_note():
    # The model says the opposite of the rule each time. Its verdict is not read.
    flagged = proposal_with_low_case(-29.62)
    client = note_client('{"verdict": "agree", "note": "Loses 29.62 EUR if the day goes against it."}')
    review = agent.review(client, flagged)
    assert (review["verdict"], review["note"]) == ("concern", "Loses 29.62 EUR if the day goes against it.")
    assert store.get_proposal(flagged)["review"]["reviewer"] == "risk_checker"  # seam 3's name
    asked = json.loads(client.asked[0]["messages"][1]["content"])
    assert asked["verdict"] == "concern"
    assert asked["proposed"] == {"action_id": ACTION, "median": 1220.96, "low": -29.62, "high": 2670.2}

    sound = proposal_with_low_case(396.19)
    review = agent.review(note_client('{"verdict": "concern", "note": "Earns in all three cases."}'), sound)
    assert review["verdict"] == "agree" and store.get_proposal(sound)["review"]["verdict"] == "agree"
    assert store.get_proposal(sound)["status"] == "pending"  # a review decides nothing


def test_the_note_is_read_past_the_models_reasoning():
    # Large 4 answers with a list of chunks, its reasoning first. Only the text is the answer.
    chunks = [SimpleNamespace(type="thinking", thinking=[SimpleNamespace(type="text", text='{"note": "a thought"}')]),
              SimpleNamespace(type="text", text='{"note": "Earns in '), SimpleNamespace(type="text", text='all cases."}')]
    assert agent.answer_text(chunks) == '{"note": "Earns in all cases."}'
    assert agent.answer_text('{"note": "plain"}') == '{"note": "plain"}' and agent.answer_text(None) == ""
    review = agent.review(note_client(chunks), proposal_with_low_case(396.19))
    assert (review["verdict"], review["note"]) == ("agree", "Earns in all cases.")


def test_the_verdict_stands_when_the_checkers_model_fails_or_cannot_be_read():
    def failing(**request):
        raise TimeoutError("no answer")

    for client in (SimpleNamespace(chat=SimpleNamespace(complete=failing)), note_client("not json"),
                   note_client('{"note": ""}')):
        flagged = proposal_with_low_case(-29.62)
        review = agent.review(client, flagged)
        assert review["verdict"] == "concern"
        assert "-29.62 EUR" in review["note"] and "1,220.96 EUR" in review["note"]  # the rule's own sentence
        assert store.get_proposal(flagged)["review"]["note"] == review["note"]


def test_a_proposal_whose_forecast_does_not_show_its_action_is_a_concern_without_a_model_call():
    level = store.save_forecast("KAUB_W", "2026-10-08 03:00:00", 24, {"forecast": []})  # from before the battery
    old = store.propose(level, "KAUB_W", "2026-10-08 03:00:00", "load_today", "a test", [], "test")
    client = note_client()
    assert agent.review(client, old)["verdict"] == "concern" and client.asked == []


def test_a_run_with_the_checker_carries_its_review_and_the_euros_it_scores(prices):
    result = agent.run_agent(Scripted(note='{"note": "Earns in all three cases."}'), "TEST_PRICE", DAY, critic=True)
    euros = battery.forecast_values(MODEL, DAY, made_up_steps(DAY))[ACTION]
    assert result["review"]["verdict"] == ("concern" if euros["low"] < 0 else "agree")
    assert result["review"]["note"] == "Earns in all three cases."
    assert result["scores"] == {"forecast_eur": euros["median"], "low_case_eur": euros["low"]}
    assert len(result["calls"]) == 2 and result["cost_usd"] > 0  # the checker's call is costed, not counted as a turn


# --- the MCP server -------------------------------------------------------------

def test_the_servers_tomorrow_follows_the_newest_price_and_no_later_day_is_forecast(prices, monkeypatch):
    monkeypatch.delenv("HACK_ASOF", raising=False)
    monkeypatch.setattr(server, "last_reading", lambda series, asof=None: {"ts": "2026-10-14 21:45:00", "value": 80.0})
    assert server.next_delivery_day("TEST_PRICE") == DAY  # 23:45 in Berlin on the 14th: tomorrow is the 15th

    def ask(**arguments) -> dict:
        return json.loads(asyncio.run(server.mcp.call_tool("get_forecast", arguments)).content[0].text)

    assert ask(series="TEST_PRICE")["day"] == "2026-10-15"
    assert ask(series="TEST_PRICE", day="2026-10-14")["day"] == "2026-10-14"  # an earlier day can be replayed
    assert "cannot be forecast yet" in ask(series="TEST_PRICE", day="2026-10-16")["error"]
    assert "YYYY-MM-DD" in ask(series="TEST_PRICE", day="tomorrow")["error"]

    monkeypatch.setenv("HACK_ASOF", "2026-12-02 22:45:00")  # winter time: 23:45 in Berlin on 2 December
    assert server.next_delivery_day("TEST_PRICE") == date(2026, 12, 3)


# --- the real prices ------------------------------------------------------------

def test_get_forecast_on_the_real_prices_is_stored_and_citable(monkeypatch):
    # Needs the model service and the loaded prices; everything above needs neither.
    loaded = (clickhouse.rows("SELECT 1 FROM system.tables WHERE database = 'hack' AND name = 'points'")
              and clickhouse.rows("SELECT 1 FROM hack.points WHERE series = 'PRICE_DE_LU' LIMIT 1"))
    if not loaded:
        pytest.skip("PRICE_DE_LU is not loaded: run scripts/load_prices.py")
    monkeypatch.setattr(price_forecast, "DATABASE", clickhouse.DB)  # the forecast it makes stays out of `hack`
    answer = tools.get_forecast("PRICE_DE_LU", DAY)
    assert [action["id"] for action in answer["actions"]] == [action["id"] for action in MODEL["action"]]
    assert len(store.get_forecast(answer["forecast_id"])["shown"]["steps"]) == 96
    cited = [{"action_id": action["id"], "case": "low", "value": action["low"]} for action in answer["actions"]]
    assert "proposal_id" in tools.propose_action(answer["forecast_id"], "hold", "a test", cited, "test")
