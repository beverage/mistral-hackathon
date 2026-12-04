"""Keep the answer to a slow or paid call on disk, so asking again costs nothing.

One JSON file per answer in data/cache/<kind>/, named by a hash of what was
asked. The file holds the question beside the answer. Forecasts
(data/cache/forecast/) are not in git: delete them after reloading a series,
because the key does not know the data changed. The agent's answers
(data/cache/agent/) are in git: each is the one sample the backtest took.
"""
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "data" / "cache"


def _path(kind: str, key: dict) -> Path:
    name = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:24]
    return ROOT / kind / f"{name}.json"


def stored(kind: str, key: dict):
    """The stored answer for (kind, key), or None."""
    path = _path(kind, key)
    return json.loads(path.read_text())["value"] if path.exists() else None


def cached(kind: str, key: dict, compute):
    """The stored answer for (kind, key), or compute() once and store it."""
    value = stored(kind, key)
    if value is None:
        value = compute()
        path = _path(kind, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        part.write_text(json.dumps({"key": key, "value": value}))
        os.replace(part, path)  # all or nothing: an interrupted run leaves no half-written answer
    return value
