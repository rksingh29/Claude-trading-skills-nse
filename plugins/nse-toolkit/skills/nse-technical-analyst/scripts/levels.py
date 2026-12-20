#!/usr/bin/env python3
"""Key price levels for an NSE index or stock: CPR, pivots, prior-period ranges, swing S/R.

  levels.py --symbol NIFTY                     # levels for the next session
  levels.py --symbol BANKNIFTY --as-of 2026-12-18
  levels.py --symbol RELIANCE --data-dir candles/ --no-dhan --json

Computes, from the last completed session (and week and month):
  CPR (pivot, BC, TC, width % and its read), classic floor pivots R1-R3/S1-S3,
  Camarilla H3/H4/L3/L4, previous day/week/month high-low-close,
  swing highs and lows from the last 120 sessions clustered into zones,
  20/50/200-DMA, ATR(14) and the expected daily range.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import indicators as I, market as M  # noqa: E402
from nse_core.timeutil import parse_date  # noqa: E402


def cpr(h, l, c) -> dict:
    p = (h + l + c) / 3
    bc = (h + l) / 2
    tc = 2 * p - bc
    lo, hi = sorted((bc, tc))
    return {"pivot": p, "bc": lo, "tc": hi, "width_pct": 100 * (hi - lo) / p}


def floor_pivots(h, l, c) -> dict:
    p = (h + l + c) / 3
    return {"R3": h + 2 * (p - l), "R2": p + (h - l), "R1": 2 * p - l, "P": p,
            "S1": 2 * p - h, "S2": p - (h - l), "S3": l - 2 * (h - p)}


def camarilla(h, l, c) -> dict:
    r = h - l
    return {"H4": c + r * 1.1 / 2, "H3": c + r * 1.1 / 4, "L3": c - r * 1.1 / 4, "L4": c - r * 1.1 / 2}


def period_hlc(rows: list[dict], key) -> dict | None:
    """H/L/C of the last completed period (week or month) before the last row's period."""
    groups = {}
    for r in rows:
        groups.setdefault(key(parse_date(r["date"])), []).append(r)
    ks = sorted(groups)
    if len(ks) < 2:
        return None
    g = groups[ks[-2]]
    return {"high": max(float(x["high"]) for x in g), "low": min(float(x["low"]) for x in g), "close": float(g[-1]["close"])}


def swing_zones(rows: list[dict], left=3, right=3, tol_pct=0.6) -> list[dict]:
    pts = []
    for i in range(left, len(rows) - right):
        h = float(rows[i]["high"]); l = float(rows[i]["low"])
        if all(h >= float(rows[j]["high"]) for j in range(i - left, i + right + 1)):
            pts.append(("R", h, rows[i]["date"]))
        if all(l <= float(rows[j]["low"]) for j in range(i - left, i + right + 1)):
            pts.append(("S", l, rows[i]["date"]))
    pts.sort(key=lambda x: x[1])
    zones = []
    for kind, px, d in pts:
        if zones and px <= zones[-1]["hi"] * (1 + tol_pct / 100):
            z = zones[-1]
            z["hi"] = max(z["hi"], px); z["lo"] = min(z["lo"], px); z["touches"] += 1; z["last"] = max(z["last"], d)
        else:
            zones.append({"lo": px, "hi": px, "touches": 1, "last": d})
    return [z for z in zones if z["touches"] >= 2]


def run(a) -> dict:
    src = M.source_from_args(a)
    rows = src.daily(a.symbol, days=400)
    if len(rows) < 30:
        raise SystemExit(f"ERROR: only {len(rows)} sessions for {a.symbol}")
    last = rows[-1]
    h, l, c = float(last["high"]), float(last["low"]), float(last["close"])
    cl = M.closes(rows)
    hi = [float(r["high"]) for r in rows]; lo = [float(r["low"]) for r in rows]
    atr = I.atr(hi, lo, cl, 14)[-1]
    cp = cpr(h, l, c)
    widths = [cpr(float(r["high"]), float(r["low"]), float(r["close"]))["width_pct"] for r in rows[-60:]]
    pct = I.percentile_rank(widths, cp["width_pct"])
    read = ("narrow CPR: trending or breakout day more likely" if pct <= 20 else
            "wide CPR: sideways or range day more likely" if pct >= 80 else "average CPR width")
    prev = rows[-2]
    pcp = cpr(float(prev["high"]), float(prev["low"]), float(prev["close"]))
    rel = ("higher value (bullish bias)" if cp["bc"] > pcp["tc"] else "lower value (bearish bias)" if cp["tc"] < pcp["bc"]
           else "overlapping value (range bias)")
    zones = swing_zones(rows[-120:])
    sup = sorted([z for z in zones if z["hi"] < c], key=lambda z: -z["hi"])[:3]
    res = sorted([z for z in zones if z["lo"] > c], key=lambda z: z["lo"])[:3]
    sm = {n: I.sma(cl, n)[-1] for n in (20, 50, 200)}
    rnd = lambda d: {k: round(v, 2) for k, v in d.items()} if d else None
    return {"symbol": M.canonical(a.symbol), "based_on": last["date"], "close": c,
            "cpr": {**rnd(cp), "width_percentile_60d": round(pct), "read": read, "vs_previous": rel},
            "floor_pivots": rnd(floor_pivots(h, l, c)), "camarilla": rnd(camarilla(h, l, c)),
            "previous_day": {"high": h, "low": l, "close": c},
            "previous_week": rnd(period_hlc(rows, lambda d: d.isocalendar()[:2])),
            "previous_month": rnd(period_hlc(rows, lambda d: (d.year, d.month))),
            "support_zones": [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in z.items()} for z in sup],
            "resistance_zones": [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in z.items()} for z in res],
            "sma": {k: round(v, 2) if v else None for k, v in sm.items()},
            "atr14": round(atr, 2), "expected_range": [round(c - atr, 2), round(c + atr, 2)], "notes": src.notes}


def to_markdown(d: dict) -> str:
    c, p, f, cm = d["cpr"], d["floor_pivots"], d["floor_pivots"], d["camarilla"]
    L = [f"## {d['symbol']} levels for the session after {d['based_on']} (close {d['close']:,.2f})", "",
         f"**CPR** {c['bc']:,.2f} - {c['tc']:,.2f} (pivot {c['pivot']:,.2f}), width {c['width_pct']:.2f}% "
         f"({c['width_percentile_60d']}th percentile of 60 days): {c['read']}; {c['vs_previous']}.", "",
         "| Level | Value |", "|---|---|"]
    for k in ("R3", "R2", "R1", "P", "S1", "S2", "S3"):
        L.append(f"| {k} | {f[k]:,.2f} |")
    L.append(f"| Camarilla H4 / H3 | {cm['H4']:,.2f} / {cm['H3']:,.2f} |")
    L.append(f"| Camarilla L3 / L4 | {cm['L3']:,.2f} / {cm['L4']:,.2f} |")
    for lbl, k in (("Prev day", "previous_day"), ("Prev week", "previous_week"), ("Prev month", "previous_month")):
        x = d[k]
        if x:
            L.append(f"| {lbl} H / L / C | {x['high']:,.2f} / {x['low']:,.2f} / {x['close']:,.2f} |")
    L.append(f"| 20 / 50 / 200-DMA | {' / '.join(f'{v:,.2f}' if v else '-' for v in d['sma'].values())} |")
    L.append(f"| ATR(14), 1-ATR range | {d['atr14']:,.2f}; {d['expected_range'][0]:,.2f} - {d['expected_range'][1]:,.2f} |")
    if d["resistance_zones"]:
        L.append("\nResistance zones: " + "; ".join(f"{z['lo']:,.0f}-{z['hi']:,.0f} ({z['touches']} touches)" for z in d["resistance_zones"]))
    if d["support_zones"]:
        L.append("Support zones: " + "; ".join(f"{z['lo']:,.0f}-{z['hi']:,.0f} ({z['touches']} touches)" for z in d["support_zones"]))
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--symbol", required=True)
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
