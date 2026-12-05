"""MCP server with the three tools a model gets. Loopback only.

    uv run python -m hack.server      # http://127.0.0.1:8765/mcp

There is no tool here that approves, rejects or executes. A person decides
with `python -m hack.decide`.

LibreChat runs in a container and reaches this server as
http://host.docker.internal:8765/mcp (config/librechat.yaml).

Each tool call is a Langfuse trace of its own; nothing here ties the calls of
one conversation together.

"Tomorrow" is the delivery day after the newest price in the database, and no
later day can be asked for. Set HACK_ASOF ("YYYY-MM-DD HH:MM:SS", UTC) to stand
in for the newest price and replay an earlier moment.

A ClickHouse without aiForecast, as the remote one, cannot make tomorrow's
forecast. With no day asked for, the server then answers for the newest
delivery day whose forecast is stored there, and says so in a note.

A proposal made here gets the risk checker's rule as its review, with the
rule's own sentences and no model call: the server holds no Mistral key.
"""
import os
from datetime import date, datetime, timedelta, timezone

from langfuse import get_client
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from hack import agent, catalogue, price_forecast, store, tools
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
        "A battery on the day-ahead electricity market. See what each action of its fixed list is forecast to "
        "earn on a delivery day, then propose one action for a person to approve or reject. "
        "You cannot approve, reject or carry out a proposal yourself. "
        "Always tell the person which delivery day an answer is for, and pass on any note that comes with it. "
        "You are not told today's date, so never work out a date yourself: for tomorrow, call get_forecast "
        "with no day, and the answer says which day that is. Pass a day only when the person names one in full."
    ),
)


def next_delivery_day(series: str) -> date:
    """The delivery day after the newest price, in Europe/Berlin: the server's "tomorrow". The model does not
    choose the clock."""
    newest = datetime.fromisoformat(os.environ.get("HACK_ASOF") or last_reading(series)["ts"])
    after = (newest + timedelta(seconds=tools.STEP_S)).replace(tzinfo=timezone.utc)
    return after.astimezone(price_forecast.BERLIN).date()


def default_day(series: str, latest: date) -> tuple[date, str]:
    """The day to answer for when none is asked: tomorrow. Where this ClickHouse can neither make tomorrow's
    forecast nor has it stored, the newest earlier day it has one for, with a note for the person."""
    if tools.can_forecast():
        return latest, ""
    stored = tools.newest_stored_day(series, latest)
    if stored is None or stored == latest:
        return latest, ""
    return stored, (f"No forecast for {latest} is stored here, and this database cannot make one. "
                    f"This is {stored}, the newest delivery day with a forecast.")


@mcp.tool()
def get_forecast(series: str = "PRICE_DE_LU", day: str = "") -> dict:
    """What each action of the battery's list is forecast to earn on one delivery day, in euros.

    For every action: the median case, a low case (charging at the 90% quantile of the price forecast and
    selling at the 10% quantile) and a high case (the other way round). Also the cheapest and the dearest
    hours of the median forecast. series is a day-ahead price series, PRICE_DE_LU. day is "YYYY-MM-DD", a
    local day in Europe/Berlin: leave it out for tomorrow, the day after the newest price.
    Returns a forecast_id to quote in propose_action, the day the answer is for, and a note when that day is
    not tomorrow.
    """
    try:
        latest = next_delivery_day(series)
        wanted, note = (date.fromisoformat(day), "") if day else default_day(series, latest)
    except LookupError as error:
        return {"error": str(error)}
    except ValueError:
        return {"error": f"day must be YYYY-MM-DD, not {day!r}"}
    if wanted > latest:
        # A model that takes the day it last worked on for today asks for the day after tomorrow. Say which
        # day tomorrow is, so its next call is the right one.
        return {"error": f"{wanted} cannot be forecast yet: the newest price allows {latest} at the latest. "
                         f"Tomorrow is {latest}: call get_forecast again with no day to get it."}
    return {**({"note": note} if note else {}), **tools.get_forecast(series, wanted)}


# The catalogue is part of the tool's description, so any client shows it to its model.
PROPOSE_ACTION = """Propose one action for a person to approve or reject. Stores it as pending; it does nothing else.

action_id must come from the catalogue below. forecast_figures are the euro figures the proposal rests on,
copied from get_forecast: [{"action_id": ..., "case": median|low|high, "value": ...}].

The answer carries risk_check, the risk checker's verdict on the stored proposal: "concern" when the action
loses money in the low case, otherwise "agree". Tell the person what it says. A concern is a flag for the
person who decides. It is not a reason to withdraw the proposal or to propose `hold` in its place.

Catalogue:
""" + "\n".join(f"- {action_id}: {description}" for action_id, description in catalogue.actions().items())


@mcp.tool(description=PROPOSE_ACTION)
def propose_action(forecast_id: str, action_id: str, reason: str, forecast_figures: list[dict]) -> dict:
    stored = tools.propose_action(forecast_id, action_id, reason, forecast_figures, proposed_by="mcp")
    if "proposal_id" in stored:
        check = agent.review(None, stored["proposal_id"])  # the rule alone: no model is called from here
        stored["risk_check"] = {"verdict": check["verdict"], "note": check["note"]}
    return stored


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
