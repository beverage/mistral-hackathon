"""Forecast, propose, approve: the loop's plumbing.

Importing the package reads .env from the repo root into the environment, so
every `python -m hack.<something>` finds its keys. A variable that is already
set, in the shell or by a test, is never overridden.
"""
import os
from pathlib import Path


def env_file(root: Path) -> Path:
    """The .env to read: the checkout's own or, in a worktree that has none, the primary checkout's."""
    git = root / ".git"
    if not (root / ".env").exists() and git.is_file():  # a worktree: "gitdir: <primary>/.git/worktrees/<name>"
        return (root / git.read_text().partition("gitdir:")[2].strip()).parents[2] / ".env"
    return root / ".env"


_ENV = env_file(Path(__file__).resolve().parent.parent)

if _ENV.exists():
    for _line in _ENV.read_text().splitlines():
        _name, _sep, _value = _line.strip().partition("=")
        if _sep and _value and not _name.startswith("#"):
            os.environ.setdefault(_name, _value.strip().strip("'\""))
