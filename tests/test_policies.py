"""The policy layer of the backtest, on made-up levels and a made-up cost table.

Nothing here reads config/costs.toml or config/actions.toml, calls a model or
touches a held-back reading.
"""
import json
from datetime import date, datetime, timedelta

import pytest

from hack import agent, cache, catalogue, clickhouse, costs, policies

MODEL = {"unit": "EUR per box", "default_action": "now", "waiting_cost_per_day": 0, "rule": "Made up.",
         "band": [{"from_cm": 100, "surcharge": 0}, {"from_cm": 50, "surcharge": 10},
                  {"from_cm": -1000, "surcharge": 40}]}
DAY = date(2026, 9, 1)
ORIGIN = datetime(2026, 9, 1, 3, 0)  # 05:00 in Germany, in UTC


@pytest.fixture(autouse=True)
def made_up_catalogue(monkeypatch):
    monkeypatch.setattr(catalogue, "wait_days", lambda: {"now": 0, "wait_1": 1, "wait_2": 2})


def levels(*by_day: float) -> dict:
    return {ORIGIN + timedelta(days=n): level for n, level in enumerate(by_day)}


def test_a_level_costs_the_surcharge_of_the_band_that_holds_it():
    assert [costs.surcharge(MODEL, level) for level in (250, 100, 99.9, 50, 49, -6)] == [0, 0, 10, 10, 40, 40]
    assert costs.describe(MODEL).splitlines()[2:] == [
        "- 100 cm or above: 0", "- from 50 cm to below 100 cm: 10", "- below 50 cm: 40"]


def test_the_agents_task_text_states_the_costs(tmp_path, monkeypatch):
    monkeypatch.setattr(costs, "PATH", tmp_path / "costs.toml")
    assert "Surcharge by level" not in agent.system_prompt()  # no cost model yet: the prompt of M2 to M4
    costs.PATH.write_text('unit = "EUR per box"\nrule = "Made up."\ndefault_action = "now"\n'
                          'waiting_cost_per_day = 0\nband = [{from_cm = 100, surcharge = 0}, '
                          '{from_cm = -1000, surcharge = 40}]\n')
    assert "Surcharge by level, in EUR per box:\n- 100 cm or above: 0\n- below 100 cm: 40" in agent.system_prompt()


def test_the_loading_day_is_read_at_the_same_local_time_across_the_clock_change():
    before = datetime(2026, 10, 24, 3, 0)  # 05:00 summer time
    assert policies.days_later(before, 1) == datetime(2026, 10, 25, 4, 0)  # 25 hours later
    assert policies.days_later(before, 2) == datetime(2026, 10, 26, 4, 0)


def test_each_policy_pays_for_the_level_on_the_day_it_loads():
    rows = policies.replay(levels(40, 60, 120), [(DAY, ORIGIN)], MODEL, {ORIGIN: "wait_1"})
    assert rows == [{"day": DAY, "level": {"now": 40, "wait_1": 60, "wait_2": 120},
                     "cost": {"now": 40, "wait_1": 10, "wait_2": 0}, "default": "now", "hindsight": "wait_2",
                     "agent": "wait_1", "no_proposal": False}]
    summary = policies.summarise(rows)
    assert (summary["default"], summary["agent"], summary["hindsight"]) == (40, 10, 0)
    assert summary["achievable"] == 40 and summary["captured"] == 30 and summary["share"] == 0.75
    assert summary["false_alarms"] == 0 and summary["waited"] == 1


def test_hindsight_takes_the_earliest_action_on_a_tie_and_a_missing_reading_drops_the_day():
    rows = policies.replay(levels(60, 70, 80), [(DAY, ORIGIN)], MODEL, {})
    assert rows[0]["hindsight"] == "now" and "agent" not in rows[0]
    assert policies.replay(levels(60, 70), [(DAY, ORIGIN)], MODEL, {}) == []  # no reading two days on


def test_a_wait_that_costs_more_is_a_false_alarm_and_counts_against_the_agent():
    decisions = [(DAY, ORIGIN), (DAY + timedelta(days=1), ORIGIN + timedelta(days=1))]
    values = levels(60, 40, 120, 120)  # day 1: waiting a day costs 40, not 10. Day 2: waiting a day saves 40
    proposed = {ORIGIN: "wait_1", ORIGIN + timedelta(days=1): None}  # the second run stored no valid proposal
    summary = policies.summarise(policies.replay(values, decisions, MODEL, proposed))
    assert (summary["default"], summary["agent"], summary["hindsight"]) == (50, 80, 0)
    assert summary["captured"] == -30 and summary["share"] == pytest.approx(-0.6)
    assert summary["false_alarms"] == 1 and summary["false_alarm_cost"] == 30
    assert summary["no_proposal"] == 1 and summary["waited"] == 1


def test_the_agent_is_not_compared_until_it_has_answered_every_time_and_no_gain_means_no_share():
    decisions = [(DAY, ORIGIN), (DAY + timedelta(days=1), ORIGIN + timedelta(days=1))]
    part = policies.summarise(policies.replay(levels(60, 40, 120, 120), decisions, MODEL, {ORIGIN: "now"}))
    assert part["agent_runs"] == 1 and "agent" not in part and "share" not in part
    flat = policies.summarise(policies.replay(levels(120, 120, 120), [(DAY, ORIGIN)], MODEL, {ORIGIN: "now"}))
    assert flat["achievable"] == 0 and flat["share"] is None


def test_the_rhines_kept_answers_are_read_under_the_prompt_they_were_given():
    # The agent's prompt is the battery's now. Friday's table still prints its agent row from these files.
    kept = [json.loads(path.read_text())["key"] for path in (cache.ROOT / "agent").glob("*.json")]
    assert kept and {key["prompt"] for key in kept} == {policies.KEPT_PROMPT}


def test_the_agent_is_asked_once_per_decision_time_and_a_failed_call_is_not_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "ROOT", tmp_path)
    scratch = clickhouse.DB
    monkeypatch.setattr(policies, "DATABASE", scratch)  # not the backtest's real database
    asked, answer = [], {"proposal": {"action_id": "wait_1"}, "proposal_id": "p-1", "trace_id": "t", "error": None,
                         "failed_call": False, "total_s": 1.0, "calls": []}

    def run_agent(client, series, origin, effort, tags):
        asked.append((origin, effort, tags))
        assert clickhouse.DB == scratch and scratch.startswith("hack_test_")
        return dict(answer)

    monkeypatch.setattr(agent, "run_agent", run_agent)
    decisions = [(DAY, ORIGIN)]
    assert policies.proposals(None, "S", decisions, "development", ask=False) == {}  # nothing stored, nothing asked
    assert policies.proposals(None, "S", decisions, "development", ask=True) == {ORIGIN: "wait_1"}
    assert policies.proposals(None, "S", decisions, "development", ask=True) == {ORIGIN: "wait_1"}
    assert asked == [(ORIGIN, "low", ("backtest", "development"))]  # the second time came from the cache

    later = [(DAY, ORIGIN + timedelta(days=1))]
    answer.update(proposal=None, proposal_id=None, failed_call=True, error="TimeoutError: no answer")
    with pytest.raises(RuntimeError, match="failed"):
        policies.proposals(None, "S", later, "development", ask=True)
    assert policies.proposals(None, "S", later, "development", ask=False) == {}  # not stored: it can be run again

    answer.update(failed_call=False, error="no valid proposal after 6 model calls")
    # the model's own failure is an answer, and is kept
    assert policies.proposals(None, "S", later, "development", ask=True) == {later[0][1]: None}
