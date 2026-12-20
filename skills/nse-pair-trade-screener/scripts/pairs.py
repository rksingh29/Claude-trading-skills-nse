#!/usr/bin/env python3
"""Find and monitor statistical pairs among NSE stocks (Engle-Granger style).

  pairs.py --symbols HDFCBANK,ICICIBANK,KOTAKBANK,AXISBANK,SBIN
  pairs.py --universe nifty50 --same-industry --min-corr 0.8
  pairs.py --pair HDFCBANK:ICICIBANK                       # monitor one pair
  pairs.py --symbols ... --data-dir candles/ --no-dhan --json

For each pair over --lookback (250) sessions of log prices:
  hedge ratio b from OLS of log(A) on log(B); spread = log(A) - b log(B)
  ADF t-statistic of the spread (lag 1); cointegrated if t < --adf-crit (-3.34, ~5% for 2 series)
  half-life of mean reversion from an AR(1) fit; z-score of the latest spread
  vs its lookback mean and standard deviation
Signals: |z| >= --entry-z (2.0) enter (short the rich leg, long the cheap leg),
|z| <= 0.5 exit, |z| >= 3.5 stop. For F&O stocks, shows a lot-matched hedge.
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import instruments, market as M, screen as S  # noqa: E402


def ols(y: list[float], x: list[float]) -> tuple[float, float]:
    n = len(x)
    mx, my = sum(x) / n, sum(y) / n
    sxx = sum((a - mx) ** 2 for a in x)
    b = sum((a - mx) * (c - my) for a, c in zip(x, y)) / sxx if sxx else 0.0
    return my - b * mx, b


def adf_t(s: list[float]) -> float:
    """t-stat of gamma in d(s_t) = a + gamma s_{t-1} + phi d(s_{t-1}) + e."""
    ds = [s[i] - s[i - 1] for i in range(1, len(s))]
    Y = ds[1:]
    X = [(1.0, s[i], ds[i - 1]) for i in range(1, len(ds))]
    k = 3
    # normal equations
    XtX = [[sum(r[i] * r[j] for r in X) for j in range(k)] for i in range(k)]
    XtY = [sum(r[i] * y for r, y in zip(X, Y)) for i in range(k)]
    inv = _inv3(XtX)
    if inv is None:
        return 0.0
    beta = [sum(inv[i][j] * XtY[j] for j in range(k)) for i in range(k)]
    res = [y - sum(b * v for b, v in zip(beta, r)) for r, y in zip(X, Y)]
    s2 = sum(e * e for e in res) / (len(Y) - k)
    se = math.sqrt(s2 * inv[1][1]) if inv[1][1] > 0 else float("inf")
    return beta[1] / se if se else 0.0


def _inv3(m):
    a, b, c = m[0]; d, e, f = m[1]; g, h, i = m[2]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-18:
        return None
    return [[(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
            [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
            [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det]]


def half_life(s: list[float]) -> float | None:
    ds = [s[i] - s[i - 1] for i in range(1, len(s))]
    _, b = ols(ds, s[:-1])
    return -math.log(2) / math.log(1 + b) if -1 < b < 0 else None


def corr_returns(a, b) -> float:
    ra = [math.log(a[i] / a[i - 1]) for i in range(1, len(a))]
    rb = [math.log(b[i] / b[i - 1]) for i in range(1, len(b))]
    n = len(ra); ma, mb = sum(ra) / n, sum(rb) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va = math.sqrt(sum((x - ma) ** 2 for x in ra)); vb = math.sqrt(sum((y - mb) ** 2 for y in rb))
    return cov / (va * vb) if va and vb else 0.0


def analyse(A, B, ca, cb, a) -> dict:
    la, lb = [math.log(x) for x in ca], [math.log(x) for x in cb]
    alpha, beta = ols(la, lb)
    spread = [x - beta * y for x, y in zip(la, lb)]
    m = sum(spread) / len(spread)
    sd = math.sqrt(sum((x - m) ** 2 for x in spread) / (len(spread) - 1))
    z = (spread[-1] - m) / sd if sd else 0.0
    t = adf_t(spread)
    hl = half_life(spread)
    sig = ("EXIT zone" if abs(z) <= a.exit_z else "STOP (spread broke out)" if abs(z) >= a.stop_z else
           f"ENTER: short {A}, long {B}" if z >= a.entry_z else f"ENTER: long {A}, short {B}" if z <= -a.entry_z else "wait")
    return {"pair": f"{A}:{B}", "a": A, "b": B, "hedge_ratio": round(beta, 3), "corr_returns": round(corr_returns(ca, cb), 3),
            "adf_t": round(t, 2), "cointegrated": t < a.adf_crit, "half_life_days": round(hl, 1) if hl else None,
            "z": round(z, 2), "signal": sig, "price_a": round(ca[-1], 2), "price_b": round(cb[-1], 2)}


def lot_hedge(r, master):
    la, lb = instruments.fno_lot_size(r["a"], master), instruments.fno_lot_size(r["b"], master)
    if not la or not lb:
        return None
    # rupee value of B needed per rupee of A is the hedge ratio (log-price regression)
    va, vb = la * r["price_a"], lb * r["price_b"]
    best = min(((i, j) for i in range(1, 6) for j in range(1, 11)),
               key=lambda ij: abs(ij[1] * vb - r["hedge_ratio"] * ij[0] * va) / (ij[0] * va))
    i, j = best
    return {"lots_a": i, "lots_b": j, "lot_a": la, "lot_b": lb,
            "mismatch_pct": round(100 * abs(j * vb - r["hedge_ratio"] * i * va) / (i * va), 1)}


def run(a) -> dict:
    src = M.source_from_args(a, need_master=(a.universe == "fno") or a.lots)
    meta = {}
    if a.pair:
        A, B = [x.strip().upper() for x in a.pair.split(":")]
        syms, pairs = [A, B], [(A, B)]
    else:
        syms, meta = S.load_symbols(a, src) if (a.universe or a.symbols) else ([], {})
        if len(syms) < 2:
            raise SystemExit("ERROR: give --symbols, --universe or --pair")
        pairs = None
    data, missing = S.load_candles(src, syms, days=a.lookback + 30, quiet=a.json, min_rows=a.lookback // 2)
    if pairs is None:
        pairs = [(x, y) for x, y in itertools.combinations(sorted(data), 2)
                 if not a.same_industry or (meta.get(x, {}).get("industry") and meta.get(x, {}).get("industry") == meta.get(y, {}).get("industry"))]
    out = []
    for A, B in pairs:
        if A not in data or B not in data:
            continue
        dates, cl = M.align({A: data[A], B: data[B]})
        if len(dates) < 60:
            continue
        ca, cb = cl[A][-a.lookback:], cl[B][-a.lookback:]
        if not a.pair and abs(corr_returns(ca, cb)) < a.min_corr:
            continue
        r = analyse(A, B, ca, cb, a)
        if a.lots and src.master_rows:
            r["lot_hedge"] = lot_hedge(r, src.master_rows)
        out.append(r)
    if not a.pair:
        out = [r for r in out if r["cointegrated"]]
    out.sort(key=lambda r: -abs(r["z"]))
    return {"lookback": a.lookback, "tested": len(pairs), "pairs": out[:a.top],
            "signals": [r for r in out if r["signal"].startswith("ENTER")],
            "notes": src.notes + ([f"missing: {', '.join(missing[:10])}"] if missing else [])}


def to_markdown(d: dict) -> str:
    L = [f"## Pairs ({d['lookback']} sessions): {len(d['pairs'])} shown, {len(d['signals'])} entry signals, {d['tested']} pairs tested", "",
         "| Pair | z | Signal | Hedge ratio | ADF t | Cointegrated | Half-life (d) | Corr | Lots A:B |",
         "|---|---|---|---|---|---|---|---|---|"]
    for r in d["pairs"]:
        lh = r.get("lot_hedge")
        lots = f"{lh['lots_a']}:{lh['lots_b']} ({lh['mismatch_pct']}% off)" if lh else "-"
        L.append(f"| {r['pair']} | {r['z']} | {r['signal']} | {r['hedge_ratio']} | {r['adf_t']} | {'yes' if r['cointegrated'] else 'no'} | "
                 f"{r['half_life_days']} | {r['corr_returns']} | {lots} |")
    L.append("\nPrefer half-lives of 5-30 sessions. Short legs need futures (or SLB) in India: intraday cash shorts must be "
             "squared off the same day. Re-test cointegration monthly; relationships break after mergers and policy shifts.")
    if d["notes"]:
        L += ["", "Notes: " + " | ".join(d["notes"])]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--symbols"); p.add_argument("--universe"); p.add_argument("--limit", type=int)
    p.add_argument("--pair", help="A:B to monitor one pair")
    p.add_argument("--same-industry", action="store_true")
    p.add_argument("--lookback", type=int, default=250)
    p.add_argument("--min-corr", type=float, default=0.7)
    p.add_argument("--adf-crit", type=float, default=-3.34)
    p.add_argument("--entry-z", type=float, default=2.0); p.add_argument("--exit-z", type=float, default=0.5)
    p.add_argument("--stop-z", type=float, default=3.5)
    p.add_argument("--lots", action="store_true", help="show lot-matched futures hedge (needs the master)")
    p.add_argument("--top", type=int, default=20)
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
