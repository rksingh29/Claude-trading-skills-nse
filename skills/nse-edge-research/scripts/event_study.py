#!/usr/bin/env python3
"""Test a trading idea on NSE daily candles: forward returns after a condition vs baseline.

  event_study.py --symbols NIFTY --signal "gap <= -1"
  event_study.py --symbols NIFTY,BANKNIFTY --signal "rsi2 < 10 and close > sma200" --horizons 1,3,5,10
  event_study.py --universe nifty50 --signal "ret_1d >= 4 and vol_x20 >= 2" --cost-bps 25
  event_study.py --symbols NIFTY --signal "dow == 1" --side short --json      # Tuesdays (Nifty expiry day)

Features available in --signal (per day, known at that day's close):
  open high low close volume ret_1d ret_5d gap (open vs prior close, %) range_pct
  sma20 sma50 sma200 rsi2 rsi14 atr_pct vol_x20 (volume / 20-day avg) dist_high_52w (%)
  dow (0=Mon..4=Fri) month day_of_month
Entry at the signal day's close (or next open with --entry next_open); exit after h sessions at the close.
Reports per horizon: events, mean and median return, win rate, t-stat vs zero and vs the
unconditional baseline, net of --cost-bps round-trip, first-half vs second-half and by-year stability.
"""
from __future__ import annotations

import argparse
import ast
import json
import math
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import indicators as I, market as M, screen as S  # noqa: E402
from nse_core.timeutil import parse_date  # noqa: E402

ALLOWED = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.BinOp, ast.Add, ast.Sub,
           ast.Mult, ast.Div, ast.Compare, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq, ast.Name, ast.Load, ast.Constant)


FEATURES = {"open", "high", "low", "close", "volume", "ret_1d", "ret_5d", "gap", "range_pct", "sma20", "sma50", "sma200",
            "rsi2", "rsi14", "atr_pct", "vol_x20", "dist_high_52w", "dow", "month", "day_of_month"}


def compile_signal(expr: str):
    tree = ast.parse(expr, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, ALLOWED):
            raise SystemExit(f"ERROR: '{type(node).__name__}' not allowed in --signal; use features, numbers, comparisons, and/or")
    unknown = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - FEATURES
    if unknown:
        raise SystemExit(f"ERROR: unknown feature(s) {', '.join(sorted(unknown))}. Available: {', '.join(sorted(FEATURES))}")
    code = compile(tree, "<signal>", "eval")
    return lambda feats: bool(eval(code, {"__builtins__": {}}, feats))


def features(rows: list[dict]) -> list[dict | None]:
    c = M.closes(rows)
    o = [float(r["open"]) for r in rows]; h = [float(r["high"]) for r in rows]; l = [float(r["low"]) for r in rows]
    v = [float(r.get("volume") or 0) for r in rows]
    s20, s50, s200 = I.sma(c, 20), I.sma(c, 50), I.sma(c, 200)
    r2, r14 = I.rsi(c, 2), I.rsi(c, 14)
    atr = I.atr(h, l, c, 14)
    v20 = I.sma(v, 20)
    hh = I.rolling_max(h, 252)
    out = []
    for i in range(len(rows)):
        if i < 21:
            out.append(None); continue
        d = parse_date(rows[i]["date"])
        out.append({"open": o[i], "high": h[i], "low": l[i], "close": c[i], "volume": v[i],
                    "ret_1d": 100 * (c[i] / c[i - 1] - 1), "ret_5d": 100 * (c[i] / c[i - 5] - 1),
                    "gap": 100 * (o[i] / c[i - 1] - 1), "range_pct": 100 * (h[i] - l[i]) / c[i - 1],
                    "sma20": s20[i] or math.nan, "sma50": s50[i] or math.nan, "sma200": s200[i] or math.nan,
                    "rsi2": r2[i] if r2[i] is not None else math.nan, "rsi14": r14[i] if r14[i] is not None else math.nan,
                    "atr_pct": 100 * atr[i] / c[i] if atr[i] else math.nan,
                    "vol_x20": v[i] / v20[i - 1] if v20[i - 1] else math.nan,
                    "dist_high_52w": 100 * (c[i] / hh[i] - 1) if hh[i] else math.nan,
                    "dow": d.weekday(), "month": d.month, "day_of_month": d.day})
    return out


def tstat(xs):
    if len(xs) < 2:
        return None
    sd = statistics.stdev(xs)
    return statistics.mean(xs) / (sd / math.sqrt(len(xs))) if sd else None


def welch(a, b):
    if len(a) < 2 or len(b) < 2:
        return None
    va, vb = statistics.variance(a), statistics.variance(b)
    se = math.sqrt(va / len(a) + vb / len(b))
    return (statistics.mean(a) - statistics.mean(b)) / se if se else None


def run(a) -> dict:
    sig = compile_signal(a.signal)
    src = M.source_from_args(a, need_master=(a.universe == "fno"))
    if a.symbols or a.universe:
        syms, _ = S.load_symbols(a, src)
    else:
        raise SystemExit("ERROR: give --symbols or --universe")
    data, missing = S.load_candles(src, syms, days=int(a.years * 365), quiet=a.json, min_rows=250)
    H = [int(x) for x in a.horizons.split(",")]
    sign = -1 if a.side == "short" else 1
    ev = {h: [] for h in H}; base = {h: [] for h in H}
    events = []
    for s, rows in data.items():
        F = features(rows)
        for i, f in enumerate(F):
            if f is None:
                continue
            entry_i = i + 1 if a.entry == "next_open" else i
            if entry_i >= len(rows):
                continue
            px = float(rows[entry_i]["open"]) if a.entry == "next_open" else f["close"]
            hit = False
            try:
                hit = sig(f)
            except ZeroDivisionError:
                pass
            for h in H:
                j = i + h
                if j >= len(rows):
                    continue
                r = sign * 100 * (float(rows[j]["close"]) / px - 1) - a.cost_bps / 100
                base[h].append(sign * 100 * (float(rows[j]["close"]) / f["close"] - 1) - a.cost_bps / 100)
                if hit:
                    ev[h].append((rows[i]["date"], r))
            if hit:
                events.append({"symbol": s, "date": rows[i]["date"]})
    res = []
    for h in H:
        xs = [r for _, r in ev[h]]
        if not xs:
            res.append({"horizon": h, "events": 0}); continue
        half = len(xs) // 2
        srt = sorted(ev[h])
        first, second = [r for _, r in srt[:half]], [r for _, r in srt[half:]]
        years = {}
        for d, r in srt:
            years.setdefault(d[:4], []).append(r)
        res.append({"horizon": h, "events": len(xs), "mean": round(statistics.mean(xs), 3), "median": round(statistics.median(xs), 3),
                    "win_rate": round(100 * sum(1 for x in xs if x > 0) / len(xs), 1),
                    "t_vs_zero": round(tstat(xs), 2) if tstat(xs) is not None else None,
                    "baseline_mean": round(statistics.mean(base[h]), 3) if base[h] else None,
                    "t_vs_baseline": round(welch(xs, base[h]), 2) if welch(xs, base[h]) is not None else None,
                    "first_half_mean": round(statistics.mean(first), 3) if first else None,
                    "second_half_mean": round(statistics.mean(second), 3) if second else None,
                    "by_year": {y: {"n": len(v), "mean": round(statistics.mean(v), 2)} for y, v in sorted(years.items())}})
    verdict = verdict_of(res, a)
    return {"signal": a.signal, "side": a.side, "entry": a.entry, "cost_bps": a.cost_bps, "symbols": len(data),
            "results": res, "verdict": verdict, "recent_events": events[-10:],
            "notes": src.notes + ([f"missing: {', '.join(missing[:10])}"] if missing else [])}


def verdict_of(res, a) -> dict:
    good = [r for r in res if r.get("events", 0) >= 30 and (r.get("t_vs_baseline") or 0) >= 2
            and (r.get("first_half_mean") or 0) > 0 and (r.get("second_half_mean") or 0) > 0 and r["mean"] > 0]
    small = all(r.get("events", 0) < 30 for r in res)
    if small:
        return {"label": "INSUFFICIENT DATA", "why": "fewer than 30 events at every horizon"}
    if good:
        hs = ", ".join(str(r["horizon"]) for r in good)
        return {"label": "CANDIDATE EDGE", "why": f"beats baseline with t >= 2 and holds in both halves at {hs}-day horizon(s), after costs"}
    return {"label": "NO EDGE", "why": "no horizon beats the baseline robustly after costs"}


def to_markdown(d: dict) -> str:
    v = d["verdict"]
    L = [f"## `{d['signal']}` ({d['side']}, entry {d['entry']}, {d['cost_bps']} bps costs, {d['symbols']} symbols): **{v['label']}**",
         v["why"] + ".", "", "| Horizon | Events | Mean % | Median % | Win % | t vs 0 | Baseline % | t vs base | 1st half | 2nd half |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for r in d["results"]:
        if not r.get("events"):
            L.append(f"| {r['horizon']}d | 0 | | | | | | | | |"); continue
        L.append(f"| {r['horizon']}d | {r['events']} | {r['mean']} | {r['median']} | {r['win_rate']} | {r['t_vs_zero']} | "
                 f"{r['baseline_mean']} | {r['t_vs_baseline']} | {r['first_half_mean']} | {r['second_half_mean']} |")
    L.append("\nEvery extra idea tested on the same data raises the chance of a false positive. Record the hypothesis "
             "before testing, and confirm a candidate out of sample or with nse-backtest-expert using real trades and charges.")
    if d["notes"]:
        L += ["", "Notes: " + " | ".join(d["notes"])]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--signal", required=True)
    p.add_argument("--symbols"); p.add_argument("--universe"); p.add_argument("--limit", type=int)
    p.add_argument("--horizons", default="1,5,10,20")
    p.add_argument("--side", choices=["long", "short"], default="long")
    p.add_argument("--entry", choices=["close", "next_open"], default="close")
    p.add_argument("--cost-bps", type=float, default=10, help="round-trip cost in basis points (index futures ~5-10, stocks ~25)")
    p.add_argument("--years", type=float, default=5)
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
