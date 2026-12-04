"""MCP server with the three tools a model gets. Loopback only.

    uv run python -m hack.server      # http://127.0.0.1:8765/mcp

There is no tool here that approves, rejects or executes. A person decides
with `python -m hack.decide`.

LibreChat runs in a container and reaches this server as
http://host.docker.internal:8765/mcp (config/librechat.yaml).

Each tool call is a Langfuse trace of its own; nothing here ties the calls of
one conversation together.

Forecasts start from the newest reading in the database. Set HACK_ASOF
("YYYY-MM-DD HH:MM:SS", UTC) to replay an earlier moment.
"""
import os
from datetime import datetime

from langfuse import get_client
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from hack import catalogue, store, tools
from hack.forecast import last_reading

HOST, PORT = "127.0.0.1", int(os.environ.get("HACK_MCP_PORT", "8765"))

# Which Host headers the server answers; any other gets HTTP 421. The loopback names are the MCP library's
# own default for a loopback server. The LibreChat container reaches this laptop under the name
# host.docker.internal, so that one name is added, for this port only. The server still listens on loopback.
SECURITY = TransportSecuritySettings(
    enable_dns_rebinding_protection=True,
    allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*", f"host.docker.internal:{PORT}"],
    allowed_origins=["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"],
)

mcp = MCPServer(
    "hack",
    instructions=(
        "Forecast a time series, then propose one action for a person to approve or reject. "
        "You cannot approve, reject or carry out a proposal yourself."
    ),
)


def clock(series: str) -> datetime:
    """The moment forecasts start from. The model does not choose it."""
    if os.environ.get("HACK_ASOF"):
        return datetime.fromisoformat(os.environ["HACK_ASOF"])
    return datetime.fromisoformat(last_reading(series)["ts"])


@mcp.tool()
def get_forecast(series: str, horizon_hours: int) -> dict:
    """Quantile forecast of a series (for example KAUB_W) from now on, with its last reading.

    One row every 6 hours: median, q10, q90, q01, q99. Times are UTC. horizon_hours is 6 to 64.
    Returns a forecast_id to quote in propose_action.
    """
    try:
        return tools.get_forecast(series, horizon_hours, clock(series))
    except LookupError as error:
        return {"error": str(error)}


# The catalogue is part of the tool's description, so any client shows it to its model.
PROPOSE_ACTION = """Propose one action for a person to approve or reject. Stores it as pending; it does nothing else.

action_id must come from the catalogue below. forecast_figures are the figures the proposal rests on,
copied from get_forecast: [{"ts": ..., "quantile": median|q10|q90|q01|q99|observed, "value": ...}].
Use quantile "observed" for the last reading.

Catalogue:
""" + "\n".join(f"- {action_id}: {description}" for action_id, description in catalogue.actions().items())


@mcp.tool(description=PROPOSE_ACTION)
def propose_action(forecast_id: str, action_id: str, reason: str, forecast_figures: list[dict]) -> dict:
    return tools.propose_action(forecast_id, action_id, reason, forecast_figures, proposed_by="mcp")


@mcp.tool()
def get_proposal(proposal_id: str) -> dict:
    """Look up a proposal: its status (pending, approved, rejected, executed), who decided and when."""
    return tools.get_proposal(proposal_id)


if __name__ == "__main__":
    store.init()
    # Start tracing now. The MCP SDK emits a span of its own per tool call once tracing is on;
    # starting here makes every call's trace look the same, the first included.
    get_client()
    mcp.run("streamable-http", host=HOST, port=PORT, transport_security=SECURITY)
