"""The approval gate (HANDOFF.md, M3): a proposal cannot be executed without a
recorded human decision, and no model has a tool that decides or executes."""
import asyncio
import json
from unittest import mock

import pytest

from hack import agent, catalogue, clickhouse, decide, server, store, tools

SHOWN = {
    "last_reading": {"ts": "2026-10-08 03:00:00", "value": -2.0},
    "forecast": [{"ts": "2026-10-08 09:00:00", "median": -1.2, "q10": -3.4, "q90": 1.0, "q01": -6.0, "q99": 3.0}],
}
FIGURES = [{"ts": "2026-10-08 09:00:00", "quantile": "median", "value": -1.2}]
ACTION = "midday_to_evening"  # from the battery's list in config/battery.toml


def new_forecast() -> str:
    return store.save_forecast("TEST_W", "2026-10-08 03:00:00", 24, SHOWN)


def new_proposal() -> str:
    return tools.propose_action(new_forecast(), ACTION, "a test", FIGURES, proposed_by="test")["proposal_id"]


def count(table: str, proposal_id: str) -> int:
    return clickhouse.rows(f"SELECT count() AS n FROM {{db:Identifier}}.{table} WHERE proposal_id = {{id:String}}",
                           {"id": proposal_id})[0]["n"]


def run_gate_sql(proposal_id: str) -> None:
    """The gate's own statement, without the Python checks around it."""
    clickhouse.run(store.GATE_SQL, {"id": proposal_id, "message": "should never be written"})


# --- the gate ---------------------------------------------------------------

def test_a_new_proposal_is_pending_with_no_decision():
    proposal = store.get_proposal(new_proposal())
    assert proposal["status"] == "pending"
    assert proposal["decision"] is None and proposal["execution"] is None


def test_a_pending_proposal_cannot_be_executed():
    proposal_id = new_proposal()
    with pytest.raises(store.NotApproved):
        store.execute(proposal_id)
    run_gate_sql(proposal_id)
    assert count("action_log", proposal_id) == 0
    assert store.get_proposal(proposal_id)["status"] == "pending"


def test_a_rejected_proposal_cannot_be_executed():
    proposal_id = new_proposal()
    store.decide(proposal_id, "rejected", "test-person")
    with pytest.raises(store.NotApproved):
        store.execute(proposal_id)
    run_gate_sql(proposal_id)
    assert count("action_log", proposal_id) == 0


def test_an_approved_proposal_runs_once_as_a_dry_run():
    proposal_id = new_proposal()
    decided = store.decide(proposal_id, "approved", "test-person", "looks right")
    assert decided["status"] == "approved"
    assert decided["decision"]["decided_by"] == "test-person"
    assert decided["decision"]["decided_at"]  # the database's clock, not the caller's

    done = store.execute(proposal_id)
    assert done["status"] == "executed"
    assert done["execution"]["dry_run"] == 1
    assert done["execution"]["message"].startswith("DRY RUN")
    assert catalogue.actions()[ACTION] in done["execution"]["message"]  # the battery's words, to be read

    with pytest.raises(store.NotApproved):
        store.execute(proposal_id)
    run_gate_sql(proposal_id)
    assert count("action_log", proposal_id) == 1


def test_a_decision_needs_a_name_and_is_final():
    proposal_id = new_proposal()
    with pytest.raises(ValueError):
        store.decide(proposal_id, "approved", "  ")
    with pytest.raises(ValueError):
        store.decide(proposal_id, "maybe", "test-person")
    store.decide(proposal_id, "rejected", "test-person")
    with pytest.raises(ValueError):
        store.decide(proposal_id, "approved", "someone-else")
    assert count("decisions", proposal_id) == 1


def test_conflicting_decision_rows_do_not_open_the_gate():
    # decide() refuses a second decision. If two rows got in some other way, the gate stays shut.
    proposal_id = new_proposal()
    clickhouse.insert("decisions", {"proposal_id": proposal_id, "decision": "approved", "decided_by": "a"})
    clickhouse.insert("decisions", {"proposal_id": proposal_id, "decision": "rejected", "decided_by": "b"})
    run_gate_sql(proposal_id)
    assert count("action_log", proposal_id) == 0


# --- what a model can reach ---------------------------------------------------

def test_the_actions_are_the_batterys_list():
    assert list(catalogue.actions())[0] == "hold" and ACTION in catalogue.actions()
    assert agent.tool_definitions()[1]["function"]["parameters"]["properties"]["action_id"]["enum"] \
        == list(catalogue.actions())
    assert f"- {ACTION}: " in server.PROPOSE_ACTION and "load_today" not in server.PROPOSE_ACTION


def test_no_model_tool_decides_or_executes():
    mcp_tools = {tool.name for tool in asyncio.run(server.mcp.list_tools())}
    assert mcp_tools == {"get_forecast", "propose_action", "get_proposal"}
    agent_tools = {tool["function"]["name"] for tool in agent.tool_definitions()}
    assert agent_tools == {"get_forecast", "propose_action"}
    assert not hasattr(tools, "decide") and not hasattr(tools, "execute")


def test_proposing_through_the_mcp_server_only_stores_a_pending_row():
    result = asyncio.run(server.mcp.call_tool("propose_action", {
        "forecast_id": new_forecast(), "action_id": "hold", "reason": "a test", "forecast_figures": FIGURES}))
    stored = json.loads(result.content[0].text)
    assert stored["status"] == "pending"
    assert count("decisions", stored["proposal_id"]) == 0
    assert count("action_log", stored["proposal_id"]) == 0


def test_a_malformed_proposal_is_not_stored():
    forecast_id = new_forecast()
    before = clickhouse.rows("SELECT count() AS n FROM {db:Identifier}.proposals")[0]["n"]
    invented = [{"ts": "2026-10-08 09:00:00", "quantile": "median", "value": 5.0}]
    for bad in (
        tools.propose_action("f-missing", ACTION, "a test", FIGURES, "test"),
        tools.propose_action(forecast_id, "sell_the_battery", "a test", FIGURES, "test"),
        tools.propose_action(forecast_id, "load_today", "a test", FIGURES, "test"),  # the Rhine's: gone
        tools.propose_action(forecast_id, ACTION, " ", FIGURES, "test"),
        tools.propose_action(forecast_id, ACTION, "a test", [], "test"),
        tools.propose_action(forecast_id, ACTION, "a test", invented, "test"),
    ):
        assert bad["error"] == "invalid proposal" and bad["problems"]
    assert clickhouse.rows("SELECT count() AS n FROM {db:Identifier}.proposals")[0]["n"] == before


def test_the_last_reading_can_be_cited_as_observed():
    observed = [{"ts": "2026-10-08 03:00:00", "quantile": "observed", "value": -2.0}]
    assert "proposal_id" in tools.propose_action(new_forecast(), ACTION, "a test", observed, "test")


# --- the human command --------------------------------------------------------

def test_the_decide_command_refuses_without_a_terminal(monkeypatch):
    proposal_id = new_proposal()
    monkeypatch.setattr(decide.sys, "stdin", mock.Mock(isatty=lambda: False))
    assert decide.main([proposal_id, "approve", "--by", "test-person"]) == 2
    assert store.get_proposal(proposal_id)["status"] == "pending"


def test_the_decide_command_records_who_and_runs_the_dry_run(monkeypatch):
    proposal_id = new_proposal()
    monkeypatch.setattr(decide.sys, "stdin", mock.Mock(isatty=lambda: True))
    assert decide.main([proposal_id, "approve", "--by", "test-person"]) == 0
    proposal = store.get_proposal(proposal_id)
    assert proposal["status"] == "executed"
    assert proposal["decision"]["decided_by"] == "test-person"


def test_the_decide_command_can_reject(monkeypatch):
    proposal_id = new_proposal()
    monkeypatch.setattr(decide.sys, "stdin", mock.Mock(isatty=lambda: True))
    assert decide.main([proposal_id, "reject", "--by", "test-person", "--note", "no"]) == 0
    assert store.get_proposal(proposal_id)["status"] == "rejected"
    assert count("action_log", proposal_id) == 0


# --- the real series ----------------------------------------------------------

def test_get_forecast_on_the_real_series_is_stored_and_citable():
    # Needs the model service and the loaded history; the gate tests above need neither.
    loaded = (clickhouse.rows("SELECT 1 FROM system.tables WHERE database = 'hack' AND name = 'points'")
              and clickhouse.rows("SELECT 1 FROM hack.points WHERE series = 'KAUB_W' LIMIT 1"))
    if not loaded:
        pytest.skip("KAUB_W is not loaded: run scripts/load_series.py")
    shown = tools.get_forecast("KAUB_W", 12, server.clock("KAUB_W"))
    assert [row["ts"] for row in shown["forecast"]] and shown["last_reading"]["ts"]
    first = shown["forecast"][0]
    cited = [{"ts": first["ts"], "quantile": "q10", "value": first["q10"]},
             {"ts": shown["last_reading"]["ts"], "quantile": "observed", "value": shown["last_reading"]["value"]}]
    assert "proposal_id" in tools.propose_action(shown["forecast_id"], "hold", "a test", cited, "test")


def test_the_server_answers_the_librechat_container_by_name_and_no_other_outside_name():
    from starlette.testclient import TestClient

    hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "test", "version": "0"}}}
    app = server.mcp.streamable_http_app(transport_security=server.SECURITY, host=server.HOST)
    with TestClient(app) as client:
        def status(host: str) -> int:
            return client.post("/mcp", json=hello, headers={
                "Host": host, "Accept": "application/json, text/event-stream"}).status_code

        assert status(f"127.0.0.1:{server.PORT}") == 200
        assert status(f"host.docker.internal:{server.PORT}") == 200  # the LibreChat container
        assert status("host.docker.internal:9999") == 421  # that name, another port
        assert status(f"example.com:{server.PORT}") == 421  # any other name

