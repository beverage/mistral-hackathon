"""The console's routes, in the scratch database conftest.py points HACK_DB at.

No test here decides anything in `hack`, and no test clicks in a browser: the trap in
docs/spec/verticals/4-screen.md. Screenshots of a decision for the pitch are made by a person.
"""
import re
from datetime import date
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from hack import clickhouse, console, store

DAY = date(2026, 10, 15)
OWN_FILES = [Path(console.__file__), console.PAGE]


@pytest.fixture
def client():
    return TestClient(console.app)


@pytest.fixture
def seeded():
    """Two made-up proposals: the first one the checker agrees with, the second flagged."""
    return console.seed(DAY)


def test_the_seeded_proposals_come_back_pending_with_their_review(seeded):
    agreed, flagged = (store.get_proposal(proposal_id) for proposal_id in seeded)
    assert agreed["status"] == "pending" and flagged["status"] == "pending"
    assert agreed["review"]["verdict"] == "agree"
    assert flagged["review"]["verdict"] == "concern"
    # The flagged one is the case the rule raises a concern for: it earns in the median and loses in the low.
    cited = {figure["case"]: figure["value"] for figure in flagged["figures"]}
    assert cited["median"] > 0 > cited["low"], "the made-up flagged proposal must show a negative low case"


def test_the_seeded_forecast_is_seam_3s_shape(seeded):
    shown = store.get_forecast(store.get_proposal(seeded[0])["forecast_id"])["shown"]
    assert shown["day"] == "2026-10-15" and shown["series"] == "PRICE_DE_LU"
    assert len(shown["steps"]) == 96
    assert set(shown["steps"][0]) == {"ts", "median", "q10", "q90"}
    assert {"id", "description", "median", "low", "high"} <= set(shown["actions"][0])


def test_the_pending_route_carries_the_forecast_and_the_windows(client, seeded):
    answer = client.get("/api/proposals")
    assert answer.status_code == 200
    waiting = {p["proposal_id"]: p for p in answer.json()}
    assert set(seeded) <= set(waiting), "every seeded proposal is pending"
    one = waiting[seeded[0]]
    assert one["forecast"]["steps"], "the page draws the band from the forecast's steps"
    assert sorted(one["windows"]) == ["charge", "discharge"], "the two windows to shade"
    charge_opens, charge_closes = one["windows"]["charge"]
    assert charge_opens < charge_closes
    # A row of the waiting list names the forecast's lowest-price and highest-price hours, beside the plan.
    for stretch in ("cheapest", "dearest"):
        hours = one["forecast"]["summary"][stretch]
        assert len(hours["from"]) == 5 and len(hours["to"]) == 5, "local clock times, HH:MM"


def test_a_row_names_the_forecasts_hours_under_the_plan_and_not_in_its_place():
    page = console.PAGE.read_text()
    assert "lowest-price hours" in page and "highest-price hours" in page
    row = page[page.index("function list()"):page.index("talking to the server")]
    assert row.index("plan(p).words") < row.index("hours(p)"), "the plan is the headline; the hours come under it"


def test_the_list_is_newest_first_and_leaves_out_proposals_from_before_the_battery(client, seeded):
    level = store.save_forecast("GAUGE_KAUB", "2026-10-14 22:00:00", 48,
                                {"last_reading": {}, "forecast": []}, model="a level forecast")
    older = store.propose(level, "GAUGE_KAUB", "2026-10-14 22:00:00", "hold", "a river idea", [], "a test")
    listed = [p["proposal_id"] for p in client.get("/api/proposals").json()]
    assert older not in listed, "a level forecast has no actions to show"
    newest_first = [p["proposal_id"] for p in reversed(store.pending()) if p["proposal_id"] in seeded]
    assert [p for p in listed if p in seeded] == newest_first, "a run's fresh proposal is at the top"
    assert older in [p["proposal_id"] for p in store.pending()], "left out of the page, not decided"


def test_one_proposal_by_id_and_an_unknown_one(client, seeded):
    assert client.get(f"/api/proposals/{seeded[0]}").json()["proposal_id"] == seeded[0]
    assert client.get("/api/proposals/p-nothing").status_code == 404


def test_approving_executes_a_dry_run(client, seeded):
    answer = client.post(f"/api/proposals/{seeded[0]}/decision",
                         json={"decision": "approved", "decided_by": "Ziad", "note": "the spread holds"})
    assert answer.status_code == 200
    decided = answer.json()
    assert decided["status"] == "executed"
    assert decided["decision"]["decided_by"] == "Ziad"
    assert "DRY RUN" in decided["execution"]["message"]
    assert "Nothing was sent or changed" in decided["execution"]["message"]


def test_rejecting_logs_nothing(client, seeded):
    answer = client.post(f"/api/proposals/{seeded[1]}/decision",
                         json={"decision": "rejected", "decided_by": "Ziad", "note": "too uncertain"})
    assert answer.status_code == 200
    assert answer.json()["status"] == "rejected"
    assert answer.json()["execution"] is None
    logged = clickhouse.rows("SELECT count() AS n FROM {db:Identifier}.action_log "
                             "WHERE proposal_id = {id:String}", {"id": seeded[1]})
    assert logged[0]["n"] == 0, "a rejection writes no row in action_log"


def test_a_second_decision_is_refused_with_409(client, seeded):
    first = client.post(f"/api/proposals/{seeded[0]}/decision",
                        json={"decision": "approved", "decided_by": "Ziad"})
    assert first.status_code == 200
    second = client.post(f"/api/proposals/{seeded[0]}/decision",
                         json={"decision": "rejected", "decided_by": "Someone else"})
    assert second.status_code == 409
    assert store.get_proposal(seeded[0])["status"] == "executed", "the first decision stands"


def test_an_empty_name_is_refused_with_400(client, seeded):
    answer = client.post(f"/api/proposals/{seeded[0]}/decision",
                         json={"decision": "approved", "decided_by": "   "})
    assert answer.status_code == 400
    assert answer.json()["error"] == "Your name is needed"
    assert store.get_proposal(seeded[0])["status"] == "pending", "nothing was decided"


def test_a_decision_that_is_neither_approve_nor_reject_is_refused(client, seeded):
    answer = client.post(f"/api/proposals/{seeded[0]}/decision",
                         json={"decision": "maybe", "decided_by": "Ziad"})
    assert answer.status_code == 400
    assert store.get_proposal(seeded[0])["status"] == "pending"


def test_the_store_being_unreachable_is_said_and_not_swallowed(client, seeded, monkeypatch):
    def dropped(*args, **kwargs):
        raise ConnectionResetError("Connection reset by peer")

    monkeypatch.setattr(store, "pending", dropped)
    listed = client.get("/api/proposals")
    assert listed.status_code == 503 and "not reachable" in listed.json()["error"]

    monkeypatch.setattr(store, "get_proposal", dropped)
    decided = client.post(f"/api/proposals/{seeded[0]}/decision",
                          json={"decision": "approved", "decided_by": "Ziad"})
    assert decided.status_code == 503


def test_seed_refuses_the_real_database(monkeypatch):
    monkeypatch.setenv("HACK_DB", "hack")
    with pytest.raises(SystemExit):
        console.seed(DAY)
    monkeypatch.delenv("HACK_DB")
    with pytest.raises(SystemExit):
        console.seed(DAY)


def test_the_page_is_served_with_the_brand_beside_it(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "/brand/tokens.css" in page.text
    assert client.get("/brand/tokens.css").status_code == 200, "the console serves brand/ at /brand/"
    assert client.get("/brand/fonts/Inter-Variable.ttf").status_code == 200, "the font, with the network off"


def test_the_console_declares_no_brand_variable_and_writes_no_colour():
    for path in OWN_FILES:
        source = path.read_text()
        assert not re.search(r"--brand-[a-z]+\s*:", source), f"{path.name} declares a brand variable of its own"
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", source), f"{path.name} writes a colour of its own"


def test_the_console_is_not_a_tool_a_model_can_reach():
    server = (Path(console.__file__).parent / "server.py").read_text()
    assert "console" not in server, "the console is not a tool on the MCP server"
    assert "SELECT" not in Path(console.__file__).read_text(), "the console holds no SQL of its own"
