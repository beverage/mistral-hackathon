"""Builds console/demo-data.js for the static prototype: real DE-LU prices, one real Timestral run for 3 Dec.

`python console/make_demo_data.py [cpu|cuda]` (uses the energy-charts cache written by backtest_prix.py).
Placeholders (agent / forecast-only backtest, MAE) stay in index.html until the backend team has the real numbers.
"""

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import torch

BERLIN = ZoneInfo("Europe/Berlin")
QH = 0.25  # hours per quarter-hour
MW, MWH, EFF = 5, 10, 0.9
DELIVERY = datetime(2026, 12, 3, tzinfo=BERLIN)
AS_OF = datetime(2026, 12, 2, 11, tzinfo=BERLIN)  # before the noon auction
FIRST_UNSEEN = datetime(2026, 10, 16, tzinfo=BERLIN)  # Timestral released 15 Oct

raw = json.load(open(os.path.join(tempfile.gettempdir(), "prix-DE-LU.json")))
ts = np.array(raw["unix_seconds"])
price = np.array(raw["price"], dtype=float)
assert (np.diff(ts) == 900).all(), "gap in the 15-min series"


def day_prices(day):
    # shortcut: always 96 qh, so 25 Oct (DST end, 100 qh) drops its last hour; fine for a demo, not for billing
    start = int(day.timestamp())
    i = np.searchsorted(ts, start)
    assert ts[i] == start
    return price[i:i + 96]


def best_window(p, lo, hi, n, cheapest):
    """Start index of the contiguous n-qh window inside [lo, hi) with the lowest (or highest) mean price."""
    sums = np.convolve(p[lo:hi], np.ones(n), "valid")
    return lo + int(np.argmin(sums) if cheapest else np.argmax(sums))


def plan(p, action):
    """Charge/sell windows (start qh, length qh) chosen on price curve p for one Action."""
    if action == "hold":
        return []
    n = 8 if action in ("full", "two") else 4  # 8 qh x 5 MW = 10 MWh
    if action == "two":  # night charge -> morning peak, midday charge -> evening peak
        return [("charge", best_window(p, 0, 28, 8, True), 8), ("sell", best_window(p, 28, 48, 8, False), 8),
                ("charge", best_window(p, 44, 68, 8, True), 8), ("sell", best_window(p, 68, 96, 8, False), 8)]
    best = None
    for split in range(n, 96 - n + 1, 4):
        c, s = best_window(p, 0, split, n, True), best_window(p, split, 96, n, False)
        v = p[s:s + n].sum() * EFF - p[c:c + n].sum()
        if best is None or v > best[0]:
            best = (v, c, s)
    return [("charge", best[1], n), ("sell", best[2], n)]


def pnl(windows, buy, sell=None):
    """€ of a plan: buy prices for charge windows, sell prices (x efficiency) for sell windows."""
    sell = buy if sell is None else sell
    e = MW * QH
    return float(sum((-buy[s:s + n].sum() if kind == "charge" else EFF * sell[s:s + n].sum()) * e for kind, s, n in windows))


NAIVE = [("charge", 8, 8), ("sell", 72, 8)]  # charge 02:00-04:00, sell 18:00-20:00, every day

# ---- one real Timestral run for the demo day ----
from timestral import TimestralForecaster  # noqa: E402

device = sys.argv[1] if len(sys.argv) > 1 else ("cuda" if torch.cuda.is_available() else "cpu")
end = np.searchsorted(ts, int(AS_OF.timestamp()))
horizon = np.searchsorted(ts, int((DELIVERY + timedelta(days=1)).timestamp())) - end
context = price[end - 4096:end]
model = TimestralForecaster.from_pretrained("mistralai/Timestral-209M", device=device)
f = model.forecast(torch.tensor(context, dtype=torch.float32)[None, None], prediction_length=int(horizon), clip_nonnegative=False)
q = {k: f.quantile(v)[0, 0].cpu().numpy()[-96:] for k, v in (("p10", 0.1), ("p50", 0.5), ("p90", 0.9))}
real = day_prices(DELIVERY)
prev = day_prices(DELIVERY - timedelta(days=1))

actions = {}
for a in ("full", "half", "two", "hold"):
    w = plan(q["p50"], a)
    actions[a] = {
        "windows": [{"kind": k, "start": s, "len": n} for k, s, n in w],
        "low": pnl(w, q["p90"], q["p10"]),  # low case: buy at p90, sell at p10
        "mid": pnl(w, q["p50"]),
        "high": pnl(w, q["p10"], q["p90"]),  # high case: buy at p10, sell at p90
        "real": pnl(w, real),
    }

# ---- naive and perfect hindsight over every unseen day (real prices only) ----
days, d = [], FIRST_UNSEEN
while d < DELIVERY + timedelta(days=2) and int((d + timedelta(days=1)).timestamp()) <= ts[-1] + 900:
    p = day_prices(d)
    days.append({"day": d.strftime("%Y-%m-%d"), "naive": pnl(NAIVE, p),
                 "perfect": max(pnl(plan(p, a), p) for a in ("full", "two", "hold")), "max": float(p.max()),
                 # the two naive forecast baselines, €/MWh mean absolute error
                 "maeYesterday": float(np.abs(day_prices(d - timedelta(days=1)) - p).mean()),
                 "maeLastWeek": float(np.abs(day_prices(d - timedelta(days=7)) - p).mean())})
    d += timedelta(days=1)

out = {
    "deliveryDay": DELIVERY.strftime("%Y-%m-%d"), "asOf": AS_OF.isoformat(), "model": "Timestral-209M (local run)",
    "contextPoints": int(context.size), "forecast": {k: np.round(v, 1).tolist() for k, v in q.items()},
    "real": np.round(real, 1).tolist(), "yesterday": np.round(prev, 1).tolist(),
    "actions": actions, "naiveToday": pnl(NAIVE, real), "backtest": days,
}
Path(__file__).with_name("demo-data.js").write_text("window.DEMO = " + json.dumps(out, indent=1) + ";\n", encoding="utf-8")

# self-check
flat = np.full(96, 100.0)
assert pnl(plan(flat, "full"), flat) < 0 and pnl([], flat) == 0
assert all(r["perfect"] >= r["naive"] - 1e-6 or r["perfect"] == 0 for r in days)
print(f"ok: {len(days)} days, 3 Dec real max {real.max():.0f}, p90 max {q['p90'].max():.0f}",
      {a: (round(v['low']), round(v['mid']), round(v['high']), round(v['real'])) for a, v in actions.items()})
