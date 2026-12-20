"""Synthetic daily candles for offline tests (deterministic)."""
import csv
import math
import random
from datetime import date, timedelta
from pathlib import Path


def trading_days(end: date, n: int) -> list[date]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def series(n=400, start=100.0, drift=0.0005, vol=0.012, seed=1, path=None, volume=1e6):
    rnd = random.Random(seed)
    px, rows = start, []
    for i in range(n):
        r = path[i] if path is not None else drift + vol * rnd.gauss(0, 1)
        o = px
        px = px * math.exp(r)
        hi = max(o, px) * (1 + abs(rnd.gauss(0, vol / 3)))
        lo = min(o, px) * (1 - abs(rnd.gauss(0, vol / 3)))
        rows.append((o, hi, lo, px, volume * (1 + 0.3 * rnd.random())))
    return rows


def write(dirpath, symbol, rows, end=date(2026, 12, 18), vols=None):
    days = trading_days(end, len(rows))
    p = Path(dirpath) / f"{symbol}.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "open", "high", "low", "close", "volume"])
        for i, (d, r) in enumerate(zip(days, rows)):
            v = vols[i] if vols is not None else r[4]
            w.writerow([d.isoformat(), round(r[0], 2), round(r[1], 2), round(r[2], 2), round(r[3], 2), round(v)])
    return p
