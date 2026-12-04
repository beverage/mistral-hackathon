"""The task and the actions a model may propose, from config/actions.toml."""
import tomllib
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "config" / "actions.toml"


def task() -> str:
    return tomllib.loads(PATH.read_text())["task"].strip()


def actions() -> dict[str, str]:
    """Action id -> description, in file order."""
    return {action["id"]: action["description"] for action in tomllib.loads(PATH.read_text())["action"]}


def wait_days() -> dict[str, int]:
    """Action id -> days after the decision on which the action is carried out."""
    return {action["id"]: action["wait_days"] for action in tomllib.loads(PATH.read_text())["action"]}
