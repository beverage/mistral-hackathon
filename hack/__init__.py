"""Forecast, propose, approve: the loop's plumbing.

Importing the package reads .env from the repo root into the environment, so
every `python -m hack.<something>` finds its keys. A variable that is already
set, in the shell or by a test, is never overridden.
"""
import os
from pathlib import Path

_ENV = Path(__file__).resolve().parent.parent / ".env"

if _ENV.exists():
    for _line in _ENV.read_text().splitlines():
        _name, _sep, _value = _line.strip().partition("=")
        if _sep and _value and not _name.startswith("#"):
            os.environ.setdefault(_name, _value.strip().strip("'\""))
