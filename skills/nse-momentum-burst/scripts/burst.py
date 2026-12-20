#!/usr/bin/env python3
"""Momentum-burst and gap screens on NSE stocks for the latest (or --as-of) session.

  burst.py                                   # F&O stocks (default)
  burst.py --universe nifty50,nifty500
  burst.py --min-gain 5 --min-turnover 20
  burst.py --data-dir candles/ --no-dhan --json

Screens (a stock can hit several):
  burst  : close up >= --min-gain (4%) on volume above the prior session,
           close in the top third of the day's range, and the prior 3 sessions
           not already up more than --max-prior-run (10%) in total
  gap    : open >= --min-gap (3%) above the prior high and held (close above
           the prior high) on volume >= --gap-volx (2.5) x the 50-day average:
           an episodic-pivot candidate
  range  : day range the widest of the last --nr (10) sessions with a close in
           the top quarter (range-expansion breakout)
Also flags a close at or near the day's price band (circuit) and stocks
breaking a 20-day closing high.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import market as M, screen as S  # noqa: E402


def check(rows: list[dict], a) -> dict | None:
    if len(rows) < 55:
        return None
    t, y = rows[-1], rows[-2]
    o, h, l, c = (float(t[k]) for k in ("open", "high", "low", "close"))
    yh, yc = float(y["high"]), float(y["close"])
    v, yv = float(t.get("volume") or 0), float(y.get("volume") or 0)
    v50 = S.avg([float(r.get("volume") or 0) for r in rows[-51:-1]])
    rng = h - l
    loc = (c - l) / rng if rng else 1.0
    gain = 100 * (c / yc - 1)
    prior_run = 100 * (yc / float(rows[-5]["close"]) - 1)
    hits = []
    if gain >= a.min_gain and v > yv and loc >= 2 / 3 and prior_run <= a.max_prior_run:
        hits.append("burst")
    gap = 100 * (o / yh - 1)
    if gap >= a.min_gap and c > yh and v50 and v >= a.gap_volx * v50:
        hits.append("gap")
    ranges = [float(r["high"]) - float(r["low"]) for r in rows[-a.nr:]]
    if rng and rng >= max(ranges) and loc >= 0.75 and gain > 0:
        hits.append("range")
    if not hits:
        return None
    closes = [float(r["close"]) for r in rows]
    return {"date": t["date"], "close": round(c, 2), "gain_pct": round(gain, 2), "gap_pct": round(gap, 2),
            "volume_x50": round(v / v50, 2) if v50 else None, "close_location": round(loc, 2),
            "prior_3d_pct": round(prior_run, 2), "hits": hits,
            "new_20d_closing_high": c >= max(closes[-21:-1]),
            "near_band": gain >= 9.5 or abs(gain - 5) < 0.15 or abs(gain - 20) < 0.3,
            "day_low": round(l, 2), "turnover_cr": round(c * v / 1e7, 2), "turnover_20d_cr": round(S.turnover_cr(rows), 2)}


def run(a) -> dict:
    src = M.source_from_args(a, need_master=(a.universe == "fno"))
    syms, meta = S.load_symbols(a, src)
    data, missing = S.load_candles(src, syms, days=120, quiet=a.json, min_rows=55)
    if not data:
        raise SystemExit("ERROR: no candles loaded. " + "; ".join(src.notes[:3]))
    as_of = max(r[-1]["date"] for r in data.values())
    stale = [s for s, r in data.items() if r[-1]["date"] != as_of]
    hits = []
    for s, rows in data.items():
        if rows[-1]["date"] != as_of:
            continue
        x = check(rows, a)
        if x and x["turnover_20d_cr"] >= a.min_turnover:
            hits.append({"symbol": s, "tag": S.tag(meta, s), "industry": meta.get(s, {}).get("industry", ""), **x})
    hits.sort(key=lambda x: (-len(x["hits"]), -x["gain_pct"]))
    by = {k: [x["symbol"] for x in hits if k in x["hits"]] for k in ("burst", "gap", "range")}
    inds = {}
    for x in hits:
        if x["industry"]:
            inds[x["industry"]] = inds.get(x["industry"], 0) + 1
    return {"as_of": as_of, "universe": a.universe, "scanned": len(data), "hits": hits, "by_screen": by,
            "industry_clusters": sorted(([k, v] for k, v in inds.items() if v >= 2), key=lambda z: -z[1]),
            "notes": src.notes + ([f"{len(stale)} stocks have no candle for {as_of}"] if stale else [])
            + ([f"missing: {', '.join(missing[:10])}"] if missing else [])}


def to_markdown(d: dict) -> str:
    b = d["by_screen"]
    L = [f"## Momentum screens {d['as_of']} ({d['universe']}, {d['scanned']} stocks): "
         f"{len(b['burst'])} bursts, {len(b['gap'])} gaps, {len(b['range'])} range expansions", ""]
    if d["hits"]:
        L += ["| Symbol | Screens | Gain % | Gap % | Vol x50d | Close loc | Prior 3d % | 20d high | Turnover Rs cr | Industry |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for x in d["hits"]:
            sym = x["symbol"] + (f" ({x['tag']})" if x["tag"] else "") + (" ⚠band" if x["near_band"] else "")
            L.append(f"| {sym} | {', '.join(x['hits'])} | {x['gain_pct']} | {x['gap_pct']} | {x['volume_x50']} | "
                     f"{x['close_location']} | {x['prior_3d_pct']} | {'yes' if x['new_20d_closing_high'] else ''} | "
                     f"{x['turnover_20d_cr']} | {x['industry']} |")
    if d["industry_clusters"]:
        L += ["", "Industry clusters: " + ", ".join(f"{k} ({v})" for k, v in d["industry_clusters"])]
    L.append("\nBursts are 3-5 day trades: enter near the close or next morning above the burst day's high, stop "
             "under the burst day's low. Gaps need a catalyst check (results, order win, policy). "
             "⚠band = close at or near a price band; liquidity is thin at the limit.")
    if d["notes"]:
        L += ["", "Notes: " + " | ".join(d["notes"])]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    S.add_universe_args(p, default="fno")
    p.add_argument("--min-gain", type=float, default=4.0)
    p.add_argument("--max-prior-run", type=float, default=10.0)
    p.add_argument("--min-gap", type=float, default=3.0)
    p.add_argument("--gap-volx", type=float, default=2.5)
    p.add_argument("--nr", type=int, default=10)
    p.add_argument("--min-turnover", type=float, default=5.0, help="min 20-day average traded value, Rs crore")
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
