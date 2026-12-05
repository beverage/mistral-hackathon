"""What the judging asks for beyond the loop: the forecast model on every stored
forecast, a critic that reviews a proposal without deciding it, a cost per run,
and a table for the forecasts of every series."""
from types import SimpleNamespace

import pytest

from hack import agent, clickhouse, store, tools

SHOWN = {
    "last_reading": {"ts": "2026-10-08 03:00:00", "value": -2.0},
    "forecast": [{"ts": "2026-10-08 09:00:00", "median": -1.2, "q10": -3.4, "q90": 1.0, "q01": -6.0, "q99": 3.0}],
}
FIGURES = [{"ts": "2026-10-08 09:00:00", "quantile": "median", "value": -1.2}]
ACTION = "midday_to_evening"  # from the battery's list in config/battery.toml


def new_proposal() -> str:
    forecast_id = store.save_forecast("TEST_W", "2026-10-08 03:00:00", 24, SHOWN, model="timestral-209m")
    return tools.propose_action(forecast_id, ACTION, "a test", FIGURES, proposed_by="test")["proposal_id"]


def fake_client(content: str):
    """A Mistral client whose one answer is `content`."""
    response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
                               usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=100))
    return SimpleNamespace(chat=SimpleNamespace(complete=lambda **_: response))


def test_a_stored_forecast_names_the_model_that_made_it():
    forecast_id = store.save_forecast("TEST_W", "2026-10-08 03:00:00", 24, SHOWN, model="timestral-209m")
    assert store.get_forecast(forecast_id)["model"] == "timestral-209m"


def test_the_critic_reviews_but_does_not_decide():
    proposal_id = new_proposal()
    verdict = agent.review(fake_client('{"verdict": "concern", "note": "the q10 is close to a dearer band"}'),
                           proposal_id)
    assert verdict["verdict"] == "concern" and verdict["call"]["prompt_tokens"] == 1000
    proposal = store.get_proposal(proposal_id)
    assert proposal["review"]["verdict"] == "concern"
    assert proposal["status"] == "pending" and proposal["decision"] is None
    with pytest.raises(store.NotApproved):
        store.execute(proposal_id)


def test_an_unreadable_critic_answer_is_a_concern():
    assert agent.parse_verdict("not json")["verdict"] == "concern"
    assert agent.parse_verdict('{"note": "no verdict"}')["verdict"] == "concern"
    assert agent.parse_verdict('{"verdict": "agree", "note": "fine"}') == {"verdict": "agree", "note": "fine"}


def test_a_review_needs_a_known_verdict_and_proposal():
    with pytest.raises(ValueError):
        store.review(new_proposal(), "test", "approved", "a critic cannot approve")
    with pytest.raises(LookupError):
        store.review("p-00000000", "test", "agree", "")


def test_a_call_has_a_cost_from_the_price_table():
    cost = agent.call_cost(agent.MODEL, 1_000_000, 1_000_000)
    price = agent.PRICES[agent.MODEL]
    assert cost["total"] == pytest.approx(price["input_per_mtok"] + price["output_per_mtok"])
    assert agent.call_cost("a-model-with-no-price", 10, 10) == {}


def test_the_table_for_every_series_forecasts_exists():
    assert clickhouse.rows("EXISTS TABLE {db:Identifier}.series_forecasts")[0]["result"] == 1
