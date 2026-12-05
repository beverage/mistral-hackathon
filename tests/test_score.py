"""What a proposal's action earned, as the score realised_eur on its trace (hack/score.py).

The prices are made up and live in a points table of the scratch database, so nothing needs the loaded series.
What would go to Langfuse is caught in a list.
"""
import json
from datetime import date, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from hack import battery, clickhouse, price_forecast, score, store, tracing

SERIES = "PRICE_SCORE_TEST"
DAY = date(2026, 10, 15)  # priced below; no other day of SERIES has a price
ACTION = "midday_to_evening"  # charges from 13:00, sells from 19:00
MODEL = battery.load()
HOURLY = {13: 20.0, 14: 20.0, 19: 200.0, 20: 200.0}  # local hour -> EUR/MWh; 80 at every other hour
EARNED = 1600.0  # 10 MWh bought at 20, and 9 MWh of them sold at 200


@pytest.fixture
def priced(monkeypatch):
    """DAY's prices for SERIES in the scratch database, read in place of hack.points."""
    db = clickhouse.DB
    monkeypatch.setattr(price_forecast, "DATABASE", db)
    clickhouse.run(f"CREATE TABLE IF NOT EXISTS {db}.points (series LowCardinality(String), ts DateTime('UTC'), "
                   "value Float64) ENGINE = MergeTree ORDER BY (series, ts)")
    if clickhouse.rows(f"SELECT 1 FROM {db}.points WHERE series = '{SERIES}' LIMIT 1"):
        return
    zone = ZoneInfo(MODEL["battery"]["zone"])
    points = [{"series": SERIES, "ts": f"{at:%Y-%m-%d %H:%M:%S}",
               "value": HOURLY.get(at.replace(tzinfo=timezone.utc).astimezone(zone).hour, 80.0)}
              for at in battery.quarter_hours(DAY, MODEL["battery"])]
    clickhouse.run(f"INSERT INTO {db}.points FORMAT JSONEachRow", data="\n".join(map(json.dumps, points)).encode())


@pytest.fixture
def sent(monkeypatch):
    """The scores that would go to Langfuse, as dicts, in place of sending them."""
    scores = []
    monkeypatch.setattr(tracing, "record_score", lambda trace_id, name, value, comment="", score_id=None: scores.append(
        {"trace_id": trace_id, "name": name, "value": value, "comment": comment, "score_id": score_id}))
    return scores


def new_proposal(action: str = ACTION, day: date = DAY, trace_id: str = "trace-of-a-test",
                 shown: dict | None = None) -> str:
    """A pending proposal of `action` for the delivery day `day`, made in the trace `trace_id`."""
    asof = f"{price_forecast.asof_for(day):%Y-%m-%d %H:%M:%S}"
    forecast_id = store.save_forecast(SERIES, asof, 96, shown or {"day": f"{day:%Y-%m-%d}", "series": SERIES,
                                                                  "actions": [], "steps": []})
    return store.propose(forecast_id, SERIES, asof, action, "a test", [], "test", trace_id)


# --- what the action earned --------------------------------------------------

def test_realised_is_what_the_action_earned_at_the_days_prices(priced):
    assert score.realised(store.get_proposal(new_proposal())) == (DAY, EARNED)
    assert score.realised(store.get_proposal(new_proposal("hold"))) == (DAY, 0.0)


def test_a_day_whose_prices_are_not_in_is_not_scored_and_hold_is_no_exception(priced):
    # `hold` earns 0 whatever the prices: without this it would be scored before its day has happened.
    for action in (ACTION, "hold"):
        with pytest.raises(LookupError, match="96 of the 96 quarter-hours of 2026-10-14 have no price"):
            score.realised(store.get_proposal(new_proposal(action, date(2026, 10, 14))))


def test_a_held_back_day_waits_for_the_pre_registration(priced, monkeypatch):
    proposal = store.get_proposal(new_proposal(day=date(2026, 10, 16)))
    monkeypatch.setattr(price_forecast, "held_back_open", lambda: False)
    with pytest.raises(LookupError, match="2026-10-16 is held back until PREREG-PRICES.md is in force"):
        score.realised(proposal)
    monkeypatch.setattr(price_forecast, "held_back_open", lambda: True)
    with pytest.raises(LookupError, match="have no price"):  # past that check: SERIES has no price on the 16th
        score.realised(proposal)


def test_a_proposal_from_before_the_battery_has_no_day_to_score(priced):
    with pytest.raises(LookupError, match="not a delivery day's"):
        score.realised(store.get_proposal(new_proposal(shown={"rows": []})))


# --- the command ---------------------------------------------------------------

def test_the_command_scores_one_proposal_on_its_trace(priced, sent, capsys):
    proposal_id = new_proposal(trace_id="trace-one")
    assert score.main([proposal_id]) == 0
    assert sent == [{"trace_id": "trace-one", "name": "realised_eur", "value": EARNED,
                     "comment": f"{ACTION} on 2026-10-15, at the day's prices. The proposal is pending.",
                     "score_id": f"realised_eur-{proposal_id}"}]  # the same id again overwrites: a second run adds nothing
    assert f"{proposal_id}  {ACTION}  2026-10-15  realised_eur 1,600.00" in capsys.readouterr().out


def test_a_proposal_that_cannot_be_scored_says_why_and_sends_nothing(priced, sent, capsys):
    unpriced, no_trace = new_proposal(day=date(2026, 10, 14)), new_proposal(trace_id="")
    assert score.main([unpriced]) == 1
    assert score.main([no_trace]) == 1
    assert score.main(["p-00000000"]) == 1
    out = capsys.readouterr().out
    assert f"{unpriced}  not scored: 96 of the 96 quarter-hours of 2026-10-14 have no price" in out
    assert f"{no_trace}  not scored: it has no trace" in out
    assert "p-00000000  not scored: no proposal p-00000000" in out
    assert sent == []


def test_with_no_id_the_command_scores_every_decided_proposal(priced, sent, capsys):
    approved, rejected, pending = (new_proposal(trace_id=f"trace-{n}") for n in ("approved", "rejected", "pending"))
    store.decide(approved, "approved", "a tester")
    store.execute(approved)
    store.decide(rejected, "rejected", "a tester")
    assert approved in store.decided() and rejected in store.decided() and pending not in store.decided()

    assert score.main([]) == 0
    mine = {s["trace_id"]: s for s in sent if s["trace_id"].startswith("trace-")}
    assert set(mine) == {"trace-approved", "trace-rejected"}  # the pending one waits for its decision
    assert mine["trace-approved"]["value"] == mine["trace-rejected"]["value"] == EARNED
    assert mine["trace-approved"]["comment"].endswith("The proposal is approved.")
    assert mine["trace-rejected"]["comment"].endswith("The proposal is rejected.")
    assert f"of {len(store.decided())} decided proposals scored" in capsys.readouterr().out


def test_a_score_given_by_hand_is_still_taken(sent):
    proposal_id = new_proposal(trace_id="trace-by-hand")
    assert score.main([proposal_id, "outcome", "0.8", "--comment", "close to the forecast"]) == 0
    assert score.main([proposal_id, "outcome", "good"]) == 0
    assert [(s["trace_id"], s["name"], s["value"], s["comment"]) for s in sent] == [
        ("trace-by-hand", "outcome", 0.8, "close to the forecast"), ("trace-by-hand", "outcome", "good", "")]
    with pytest.raises(SystemExit):  # a name with no value is neither kind of score
        score.main([proposal_id, "outcome"])


# --- what Langfuse is sent -----------------------------------------------------

def test_a_score_keeps_the_id_it_is_given_so_a_second_send_overwrites(monkeypatch):
    created = []
    monkeypatch.setattr(tracing, "get_client", lambda: SimpleNamespace(
        create_score=lambda **given: created.append(given), flush=lambda: None))
    tracing.record_score("a-trace", "realised_eur", 12.5, "a comment", score_id="realised_eur-p-1")
    tracing.record_score("a-trace", "outcome", "good")
    assert created[0] == {"trace_id": "a-trace", "name": "realised_eur", "value": 12.5, "comment": "a comment",
                          "score_id": "realised_eur-p-1"}
    assert created[1] == {"trace_id": "a-trace", "name": "outcome", "value": "good", "comment": None}


def test_a_trace_has_no_address_where_langfuse_cannot_give_one(monkeypatch):
    # With no keys, as in CI, the SDK's client raises when asked for an address; so does one that cannot reach
    # Langfuse. The address is only printed: a command must not end on it after the decision or the score stands.
    def refuses(trace_id):
        raise AttributeError("Langfuse client is not initialized")

    monkeypatch.setattr(tracing, "get_client", lambda: SimpleNamespace(get_trace_url=refuses))
    assert tracing.trace_url("a-trace") == ""
    monkeypatch.setattr(tracing, "get_client", lambda: SimpleNamespace(get_trace_url=lambda trace_id: "http://x/a-trace"))
    assert tracing.trace_url("a-trace") == "http://x/a-trace"
    assert tracing.trace_url("") == ""
