"""The battery: what a day's charge and discharge earns on that day's prices. Pure functions, no database.

config/battery.toml states the battery and a fixed list of actions: `hold`, and pairs of a charge window and a
later discharge window on the clock the file names (Berlin). For one local day and its prices:

  value()           what one action earned, in euros
  best_action()     the action of the list that earned most, in hindsight
  best_free_plan()  what any charge block followed by any later discharge block could have earned; the gap to
                    best_action() is what the fixed list gives up

The arithmetic. A charge buys `energy_mwh` at `power_mw`, spread evenly over its window. The discharge sells
that energy times `round_trip_efficiency`, spread evenly over its window: the loss is taken once, on the energy
sold. Each quarter-hour is paid at its own price. Nothing else is counted: no fee, no tariff, no wear, and the
battery does not move the price. It starts and ends every day empty.

Prices are (UTC time, EUR/MWh) pairs at 15-minute steps, or a dict of the same. A time without a zone is UTC,
as it is everywhere in this repo. A local day has 96 quarter-hours, 92 on the day the clocks go forward and 100
on the day they go back.
"""
import tomllib
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

PATH = Path(__file__).resolve().parent.parent / "config" / "battery.toml"
STEP = timedelta(minutes=15)
HOLD = "hold"
FIRST_OPENING = timedelta(hours=3)  # no window opens earlier on the clock: the rules are in config/battery.toml


class MissingPrice(LookupError):
    """A quarter-hour the valuation needs has no price."""


def load(path: Path = PATH) -> dict:
    """The battery under "battery" and the actions, in file order, under "action". A list that breaks a rule
    written in config/battery.toml is refused."""
    model = tomllib.loads(path.read_text())
    check(model)
    return model


def check(model: dict) -> None:
    """Raise ValueError unless the battery and the list keep the rules written in config/battery.toml."""
    battery, ids = model["battery"], [action["id"] for action in model["action"]]
    if battery["cycles_per_day"] != 1:
        raise ValueError("cycles_per_day must be 1: one cycle a day is all this file values")
    if ids[0] != HOLD or len(set(ids)) != len(ids):
        raise ValueError(f"the list starts with {HOLD!r} and names every action once")
    length = window_steps(battery) * STEP
    for action in model["action"][1:]:
        charge, discharge = (datetime.combine(date.min, time.fromisoformat(action[key])) - datetime.min
                             for key in ("charge", "discharge"))
        if charge % STEP or discharge % STEP:
            raise ValueError(f"{action['id']}: a window opens on a quarter-hour")
        if charge < FIRST_OPENING:
            raise ValueError(f"{action['id']}: no window opens before 03:00, clear of the clock-change hour")
        if discharge < charge + length or discharge + length > timedelta(days=1):
            raise ValueError(f"{action['id']}: the discharge opens once the charge has closed and closes by midnight")


def window_steps(battery: dict) -> int:
    """Quarter-hours in a window: how long a full charge, or a full discharge, takes at full power."""
    steps = battery["energy_mwh"] / battery["power_mw"] * (timedelta(hours=1) / STEP)
    if steps < 1 or steps != int(steps):
        raise ValueError("energy_mwh / power_mw must be a whole number of quarter-hours")
    return int(steps)


def quarter_hours(day: date, battery: dict) -> list[datetime]:
    """The UTC time of every quarter-hour of the local `day`, in order: 96, or 92 or 100 on a clock change."""
    zone = ZoneInfo(battery["zone"])
    first, end = (_utc(datetime.combine(start, time(), tzinfo=zone)) for start in (day, day + timedelta(days=1)))
    return [first + n * STEP for n in range((end - first) // STEP)]


def window(day: date, opens: str, battery: dict) -> list[datetime]:
    """The UTC quarter-hours of the window that opens at the local clock time `opens`, such as "03:00"."""
    first = _utc(datetime.combine(day, time.fromisoformat(opens), tzinfo=ZoneInfo(battery["zone"])))
    return [first + n * STEP for n in range(window_steps(battery))]


def value(model: dict, action_id: str, day: date, prices) -> float:
    """Euros `action_id` earned on the local `day`: the energy sold at the discharge window's prices, minus the
    energy bought at the charge window's prices. `hold` earns 0.

    Negative when the spread does not pay for the loss. Raises MissingPrice when a quarter-hour of either
    window has no price."""
    action = next((action for action in model["action"] if action["id"] == action_id), None)
    if action is None:
        raise LookupError(f"no action {action_id!r} in the list")
    if action_id == HOLD:
        return 0.0
    known, battery = _by_time(prices), model["battery"]
    charge, discharge = (sum(_price(known, at) for at in window(day, action[key], battery))
                         for key in ("charge", "discharge"))
    return _euros(battery, charge, discharge)


def values(model: dict, day: date, prices) -> dict[str, float]:
    """Action id -> euros on the local `day`, for the whole list in file order."""
    known = _by_time(prices)
    return {action["id"]: value(model, action["id"], day, known) for action in model["action"]}


def forecast_values(model: dict, day: date, steps: list[dict]) -> dict[str, dict[str, float]]:
    """Action id -> {"median", "low", "high"} in euros, in file order.
    median: value() on the medians. low: the charge window priced at q90 and the discharge window at q10.
    high: the other way round. hold is 0 in all three.

    `steps` are forecast rows with "ts" (a UTC datetime, or its text as fetch_forecast returns it), "median",
    "q10" and "q90". Raises MissingPrice when a quarter-hour of a window has no row."""
    when = [step["ts"] if isinstance(step["ts"], datetime) else datetime.fromisoformat(step["ts"]) for step in steps]
    case = {key: _by_time(zip(when, (step[key] for step in steps))) for key in ("median", "q10", "q90")}
    battery, out = model["battery"], {}
    for action in model["action"]:
        if action["id"] == HOLD:
            out[HOLD] = {"median": 0.0, "low": 0.0, "high": 0.0}
            continue
        charge, discharge = (window(day, action[key], battery) for key in ("charge", "discharge"))
        total = {(side, key): sum(_price(case[key], at) for at in hours)
                 for side, hours in (("charge", charge), ("discharge", discharge)) for key in case}
        out[action["id"]] = {"median": _euros(battery, total["charge", "median"], total["discharge", "median"]),
                             "low": _euros(battery, total["charge", "q90"], total["discharge", "q10"]),
                             "high": _euros(battery, total["charge", "q10"], total["discharge", "q90"])}
    return out


def best_action(model: dict, day: date, prices) -> tuple[str, float]:
    """Hindsight over the fixed list: the action that earned most on `day`, and its euros."""
    worth = values(model, day, prices)
    best = max(worth, key=worth.get)  # the first in the file on a tie, so `hold` unless something earns
    return best, worth[best]


def best_free_plan(model: dict, day: date, prices) -> dict:
    """Hindsight with no list: the most one cycle could have earned on the local `day`.

    Any charge block as long as a window, then any discharge block that starts once it has ended, both inside
    the day and starting on any quarter-hour. Returns {"charge", "discharge", "value"}: the UTC times at which
    the two blocks start and the euros, or None, None and 0.0 when no pair beats doing nothing. The earliest
    pair on a tie. Raises MissingPrice unless every quarter-hour of the day has a price."""
    known, battery = _by_time(prices), model["battery"]
    times, steps = quarter_hours(day, battery), window_steps(battery)
    day_prices = [_price(known, at) for at in times]
    blocks = [sum(day_prices[n:n + steps]) for n in range(len(times) - steps + 1)]  # by the block's first step
    best = {"charge": None, "discharge": None, "value": 0.0}
    for charge in range(len(blocks)):
        for discharge in range(charge + steps, len(blocks)):
            euros = _euros(battery, blocks[charge], blocks[discharge])
            if euros > best["value"]:
                best = {"charge": times[charge], "discharge": times[discharge], "value": euros}
    return best


def _euros(battery: dict, charge_prices: float, discharge_prices: float) -> float:
    """Euros for one cycle, to the cent, from the summed quarter-hour prices of its two windows."""
    mwh = battery["power_mw"] * (STEP / timedelta(hours=1))  # bought in each quarter-hour of the charge
    return round(mwh * (battery["round_trip_efficiency"] * discharge_prices - charge_prices), 2)


def _utc(at: datetime) -> datetime:
    """The same instant as a UTC time without a zone."""
    return at.astimezone(timezone.utc).replace(tzinfo=None) if at.tzinfo else at


def _by_time(prices) -> dict[datetime, float]:
    """The prices keyed by UTC time without a zone, from pairs or from a dict."""
    return {_utc(at): price for at, price in dict(prices).items()}


def _price(known: dict, at: datetime) -> float:
    if known.get(at) is None:
        raise MissingPrice(f"no price for {at:%Y-%m-%d %H:%M} UTC")
    return known[at]
