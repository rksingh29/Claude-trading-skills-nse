#!/usr/bin/env python3
"""Minervini volatility contraction pattern (VCP) screen on NSE stocks.

  vcp.py                                    # Nifty 50 + Nifty 500
  vcp.py --universe nifty50
  vcp.py --universe fno --max-last-contraction 10
  vcp.py --symbols TATAMOTORS,DIXON --data-dir candles/ --no-dhan --json > vcp.json

Stage 1, trend template (all 8 must pass, RS rating >= --min-rs):
  price > 150 and 200-DMA; 150 > 200-DMA; 200-DMA rising for a month;
  50 > 150 and 200-DMA; price > 50-DMA; >= 25% above the 52-week low;
  within 25% of the 52-week high; RS rating >= 70.
Stage 2, the base (last --base-days sessions from its highest high):
  - swing pullbacks found with a --swing-pct zigzag on highs and lows
  - at least --min-contractions pullbacks, each shallower than the one before
    (allowing --tolerance), the first no deeper than --max-first (35%)
  - the last no deeper than --max-last-contraction (12%)
  - volume dry-up: 10-day average volume below --dryup x the 50-day average
  - price within --max-from-pivot (5%) below the pivot (the last pullback's high)
Pivot = last contraction high; stop = last contraction low.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import market as M, screen as S  # noqa: E402


def zigzag(rows: list[dict], pct: float) -> list[tuple[str, int, float]]:
    """Alternating swing points [('H'|'L', index, price)] using highs and lows."""
    pts = []
    trend = None
    ext_i, ext_p = 0, float(rows[0]["high"])
    low_i, low_p = 0, float(rows[0]["low"])
    for i, r in enumerate(rows):
        h, l = float(r["high"]), float(r["low"])
        if trend in (None, "up"):
            if h >= ext_p:
                ext_i, ext_p = i, h
            if l <= ext_p * (1 - pct / 100):
                pts.append(("H", ext_i, ext_p))
                trend, low_i, low_p = "down", i, l
                continue
        if trend == "down":
            if l <= low_p:
                low_i, low_p = i, l
            if h >= low_p * (1 + pct / 100):
                pts.append(("L", low_i, low_p))
                trend, ext_i, ext_p = "up", i, h
        if trend is None and l < low_p:
            low_i, low_p = i, l
    if trend == "down":
        pts.append(("L", low_i, low_p))
    elif trend == "up":
        pts.append(("H", ext_i, ext_p))
    return pts


def contractions(rows: list[dict], swing_pct: float) -> list[dict]:
    """Peak-to-trough pullbacks starting at the base's highest high."""
    top = max(range(len(rows)), key=lambda i: float(rows[i]["high"]))
    base = rows[top:]
    if len(base) < 5:
        return []
    pts = zigzag(base, swing_pct)
    out = []
    for a, b in zip(pts, pts[1:]):
        if a[0] == "H" and b[0] == "L":
            out.append({"high": round(a[2], 2), "high_date": base[a[1]]["date"],
                        "low": round(b[2], 2), "low_date": base[b[1]]["date"],
                        "depth_pct": round(100 * (1 - b[2] / a[2]), 2), "sessions": b[1] - a[1]})
    return out


def analyse_base(rows: list[dict], a) -> dict:
    base = rows[-a.base_days:]
    cs = contractions(base, a.swing_pct)
    vol = [float(r.get("volume") or 0) for r in rows]
    v10, v50 = S.avg(vol[-10:]), S.avg(vol[-50:])
    dry = (v10 / v50) if v50 else None
    res = {"contractions": cs, "n_contractions": len(cs), "volume_ratio_10_50": round(dry, 2) if dry else None}
    reasons = []
    if len(cs) < a.min_contractions:
        reasons.append(f"{len(cs)} contraction(s), need {a.min_contractions}")
    else:
        depths = [c["depth_pct"] for c in cs]
        if depths[0] > a.max_first:
            reasons.append(f"first pullback {depths[0]}% deeper than {a.max_first}%")
        if any(d2 > d1 * (1 + a.tolerance) for d1, d2 in zip(depths, depths[1:])):
            reasons.append("pullbacks not progressively shallower: " + " → ".join(f"{d:.0f}%" for d in depths))
        if depths[-1] > a.max_last_contraction:
            reasons.append(f"last pullback {depths[-1]}% deeper than {a.max_last_contraction}%")
    if dry is None:
        reasons.append("no volume data")
    elif dry > a.dryup:
        reasons.append(f"no volume dry-up (10/50-day volume {dry:.2f})")
    if cs:
        pivot, stop = cs[-1]["high"], cs[-1]["low"]
        px = float(rows[-1]["close"])
        res.update({"pivot": pivot, "stop": stop, "close": px,
                    "pct_below_pivot": round(100 * (1 - px / pivot), 2),
                    "risk_pct_from_pivot": round(100 * (1 - stop / pivot), 2)})
        if px > pivot * 1.05:
            reasons.append(f"already {100 * (px / pivot - 1):.1f}% above the pivot (extended)")
        elif px < pivot * (1 - a.max_from_pivot / 100):
            reasons.append(f"{res['pct_below_pivot']}% below the pivot (not tight yet)")
        res["status"] = "breaking out" if px > pivot else "in base"
    res["pass"] = not reasons
    res["reasons"] = reasons
    return res


def run(a) -> dict:
    src = M.source_from_args(a, need_master=(a.universe == "fno"))
    syms, meta = S.load_symbols(a, src)
    data, missing = S.load_candles(src, syms, days=400, quiet=a.json, min_rows=200)
    if not data:
        raise SystemExit("ERROR: no stock with 200+ sessions loaded. " + "; ".join(src.notes[:3] + missing[:3]))
    ratings = S.rs_ratings({s: M.closes(r) for s, r in data.items()})
    passed, near, tt_pass = [], [], 0
    for s, rows in data.items():
        tt = S.trend_template(rows, ratings.get(s), a.min_rs)
        if not tt["pass"]:
            continue
        tt_pass += 1
        b = analyse_base(rows, a)
        rec = {"symbol": s, "tag": S.tag(meta, s), "industry": meta.get(s, {}).get("industry", ""),
               "rs_rating": ratings.get(s), "turnover_cr": round(S.turnover_cr(rows), 2),
               "pct_from_52w_high": tt["pct_from_52w_high"], **b}
        if a.min_turnover and rec["turnover_cr"] < a.min_turnover:
            continue
        (passed if b["pass"] else near).append(rec)
    passed.sort(key=lambda x: (x.get("pct_below_pivot", 99), -x["rs_rating"]))
    near = [x for x in near if len(x["reasons"]) == 1]
    near.sort(key=lambda x: -x["rs_rating"])
    as_of = max(r[-1]["date"] for r in data.values())
    return {"as_of": as_of, "universe": a.universe, "scanned": len(data), "trend_template_pass": tt_pass,
            "vcp": passed, "near_misses": near[:15], "missing": len(missing),
            "notes": src.notes + ([f"missing: {', '.join(missing[:10])}" + (" ..." if len(missing) > 10 else "")] if missing else [])}


def to_markdown(d: dict) -> str:
    L = [f"## VCP screen {d['as_of']} ({d['universe']}): **{len(d['vcp'])} setups**",
         f"{d['scanned']} stocks scanned, {d['trend_template_pass']} pass the trend template.", ""]
    if d["vcp"]:
        L += ["| Symbol | RS | Status | Close | Pivot | Below pivot | Stop | Risk from pivot | Contractions | Vol 10/50 | Turnover Rs cr |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for x in d["vcp"]:
            depths = " → ".join(f"{c['depth_pct']:.0f}%" for c in x["contractions"])
            sym = x["symbol"] + (f" ({x['tag']})" if x["tag"] else "")
            L.append(f"| {sym} | {x['rs_rating']} | {x['status']} | {x['close']:,.2f} | {x['pivot']:,.2f} | {x['pct_below_pivot']}% | "
                     f"{x['stop']:,.2f} | {x['risk_pct_from_pivot']}% | {depths} | {x['volume_ratio_10_50']} | {x['turnover_cr']} |")
    if d["near_misses"]:
        L += ["", "Near misses (trend template passes, one base rule fails):"]
        L += [f"- {x['symbol']} (RS {x['rs_rating']}): {x['reasons'][0]}" for x in d["near_misses"]]
    L.append("\nPlan any setup with nse-breakout-planner (`plan.py --from-vcp vcp.json`).")
    if d["notes"]:
        L += ["", "Notes: " + " | ".join(d["notes"])]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    S.add_universe_args(p)
    p.add_argument("--min-rs", type=int, default=70)
    p.add_argument("--base-days", type=int, default=120, help="sessions to look back for the base")
    p.add_argument("--swing-pct", type=float, default=4.0, help="zigzag threshold for swings")
    p.add_argument("--min-contractions", type=int, default=2)
    p.add_argument("--tolerance", type=float, default=0.1, help="a pullback may be 10%% deeper than the prior one")
    p.add_argument("--max-first", type=float, default=35.0)
    p.add_argument("--max-last-contraction", type=float, default=12.0)
    p.add_argument("--dryup", type=float, default=0.8, help="max 10-day / 50-day volume")
    p.add_argument("--max-from-pivot", type=float, default=5.0)
    p.add_argument("--min-turnover", type=float, default=5.0, help="min 20-day average traded value, Rs crore")
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
