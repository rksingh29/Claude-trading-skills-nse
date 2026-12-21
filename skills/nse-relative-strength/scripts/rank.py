#!/usr/bin/env python3
"""Rank NSE stocks by relative strength against the Nifty 500.

  rank.py                                   # Nifty 50 + Nifty 500 (tags Nifty 50 members)
  rank.py --universe nifty50
  rank.py --universe fno --top 40
  rank.py --universe my_list.txt --data-dir candles/ --no-dhan --json

RS rating 1-99: percentile of the weighted 12-month return
(0.4 x 3m + 0.2 x 6m + 0.2 x 9m + 0.2 x 12m) across the universe.
Also: 1, 3, 6 and 12-month returns minus the benchmark, whether the RS line
(stock / benchmark) is at a 52-week high, distance from the 52-week high,
and industry leaders when the universe CSV has an Industry column.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import market as M, screen as S  # noqa: E402


def run(a) -> dict:
    src = M.source_from_args(a, need_master=(a.universe == "fno"))
    syms, meta = S.load_symbols(a, src)
    data, missing = S.load_candles(src, syms, days=400, quiet=a.json, min_rows=70)
    if not data:
        raise SystemExit("ERROR: no candles loaded. " + "; ".join(src.notes[:3] + missing[:3]))
    bench_rows = src.daily(a.benchmark, days=400)
    bench = {r["date"]: float(r["close"]) for r in bench_rows}
    bc = M.closes(bench_rows)
    ratings = S.rs_ratings({s: M.closes(r) for s, r in data.items()})
    rows = []
    for s, r in data.items():
        if s not in ratings:
            continue
        c = M.closes(r)
        hi = max(float(x["high"]) for x in r[-252:])
        row = {"symbol": s, "tag": S.tag(meta, s), "industry": meta.get(s, {}).get("industry", ""),
               "rs_rating": ratings[s], "close": round(c[-1], 2),
               "weighted_return": round(S.weighted_return(c), 2),
               "rs_line_new_high": S.rs_line_new_high(c, bench, [x["date"] for x in r]),
               "pct_from_52w_high": round(100 * (c[-1] / hi - 1), 2),
               "turnover_cr": round(S.turnover_cr(r), 2)}
        for k, n in (("1m", 21), ("3m", 63), ("6m", 126), ("12m", 252)):
            sr, br = S.ret(c, n), S.ret(bc, n)
            row[f"ret_{k}"] = sr
            row[f"rel_{k}"] = round(sr - br, 2) if sr is not None and br is not None else None
        rows.append(row)
    rows.sort(key=lambda x: (-x["rs_rating"], -x["weighted_return"]))
    if a.min_turnover:
        rows = [x for x in rows if x["turnover_cr"] >= a.min_turnover]
    inds = {}
    for x in rows:
        if x["industry"]:
            inds.setdefault(x["industry"], []).append(x["rs_rating"])
    industries = sorted(({"industry": k, "avg_rs": round(sum(v) / len(v), 1), "stocks": len(v)}
                         for k, v in inds.items() if len(v) >= 3), key=lambda z: -z["avg_rs"])
    return {"as_of": bench_rows[-1]["date"], "universe": a.universe, "benchmark": M.canonical(a.benchmark),
            "ranked": len(rows), "missing": len(missing), "top": rows[:a.top],
            "rs_line_new_highs": [x["symbol"] for x in rows if x["rs_line_new_high"]][:25],
            "industries": industries[:10], "all": rows if a.all else None,
            "notes": src.notes + ([f"missing: {', '.join(missing[:10])}" + (" ..." if len(missing) > 10 else "")] if missing else [])}


def to_markdown(d: dict) -> str:
    L = [f"## Relative strength {d['as_of']} vs {d['benchmark']}: top {len(d['top'])} of {d['ranked']} ({d['universe']})", "",
         "| # | Symbol | RS | 1M rel | 3M rel | 6M rel | 12M rel | RS line high | From 52w high | Turnover Rs cr | Industry |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for i, x in enumerate(d["top"], 1):
        sym = x["symbol"] + (f" ({x['tag']})" if x["tag"] else "")
        L.append(f"| {i} | {sym} | {x['rs_rating']} | {x['rel_1m']} | {x['rel_3m']} | {x['rel_6m']} | {x['rel_12m']} | "
                 f"{'yes' if x['rs_line_new_high'] else ''} | {x['pct_from_52w_high']}% | {x['turnover_cr']} | {x['industry']} |")
    if d["industries"]:
        L += ["", "Strongest industries (average RS, 3+ stocks): " +
              ", ".join(f"{z['industry']} {z['avg_rs']}" for z in d["industries"][:6])]
    if d["rs_line_new_highs"]:
        L += ["", "RS line at a 52-week high: " + ", ".join(d["rs_line_new_highs"][:15])]
    L.append("\nRelative returns are percentage points versus the benchmark. N50 = Nifty 50 member.")
    if d["notes"]:
        L += ["", "Notes: " + " | ".join(d["notes"])]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    S.add_universe_args(p)
    p.add_argument("--top", type=int, default=30)
    p.add_argument("--min-turnover", type=float, default=0, help="min 20-day average traded value, Rs crore")
    p.add_argument("--all", action="store_true", help="include every ranked stock in --json")
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
