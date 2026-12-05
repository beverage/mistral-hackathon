"""The task a model is given, and the actions it may propose.

The actions are the battery's fixed list in config/battery.toml: the gate, the tool schema and the MCP server
all take them from actions(). The task text is in config/actions.toml. That file's own [[action]] entries are
the Rhine's: they stay for wait_days(), which only the Rhine backtest (hack/policies.py) uses.
"""
import tomllib
from pathlib import Path

from hack import battery

PATH = Path(__file__).resolve().parent.parent / "config" / "actions.toml"


def task() -> str:
    return tomllib.loads(PATH.read_text())["task"].strip()


def actions() -> dict[str, str]:
    """Action id -> description, in file order: the battery's list, `hold` first."""
    return {action["id"]: action["description"] for action in battery.load()["action"]}


def wait_days() -> dict[str, int]:
    """Action id -> days after the decision on which the Rhine's action is carried out."""
    return {action["id"]: action["wait_days"] for action in tomllib.loads(PATH.read_text())["action"]}
