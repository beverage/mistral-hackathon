"""Keep the answer to a slow or paid call on disk, so asking again costs nothing.

One JSON file per answer in data/cache/<kind>/, named by a hash of what was
asked. The file holds the question beside the answer. data/cache/ is not in
git. Delete it after reloading a series: the key does not know the data changed.
"""
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "data" / "cache"


def cached(kind: str, key: dict, compute):
    """The stored answer for (kind, key), or compute() once and store it."""
    name = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:24]
    path = ROOT / kind / f"{name}.json"
    if path.exists():
        return json.loads(path.read_text())["value"]
    value = compute()
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps({"key": key, "value": value}))
    os.replace(part, path)  # all or nothing: an interrupted run leaves no half-written answer
    return value
