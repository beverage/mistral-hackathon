"""The cost model, from config/costs.toml: what loading costs at a given level."""
import tomllib
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "config" / "costs.toml"


def load() -> dict | None:
    """The cost model with its bands highest first, or None while config/costs.toml does not exist."""
    if not PATH.exists():
        return None
    model = tomllib.loads(PATH.read_text())
    model["band"] = sorted(model["band"], key=lambda band: -band["from_cm"])
    return model


def surcharge(model: dict, level: float) -> float:
    """The surcharge of the band that holds `level`. The lowest band takes everything below the others."""
    for band in model["band"][:-1]:
        if level >= band["from_cm"]:
            return band["surcharge"]
    return model["band"][-1]["surcharge"]


def describe(model: dict) -> str:
    """The cost model in words, for the agent's task text."""
    bands = model["band"]
    lines = [f"- {bands[0]['from_cm']} cm or above: {bands[0]['surcharge']}"]
    lines += [f"- from {band['from_cm']} cm to below {above['from_cm']} cm: {band['surcharge']}"
              for above, band in zip(bands, bands[1:-1])]
    lines.append(f"- below {bands[-2]['from_cm']} cm: {bands[-1]['surcharge']}")
    return f"{model['rule'].strip()}\nSurcharge by level, in {model['unit']}:\n" + "\n".join(lines)
