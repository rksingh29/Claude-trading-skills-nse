#!/usr/bin/env python3
"""Trend score (0-100) and stage for Nifty, Bank Nifty and sector indices.

  trend.py                                   # Nifty 50, Bank Nifty, Fin Nifty, Midcap Select, Nifty 500
  trend.py --sectors                         # plus the sector indices
  trend.py --indices "NIFTY 50,NIFTY IT" --json
  trend.py --data-dir candles/ --no-dhan     # NIFTY_50.csv, NIFTY_BANK.csv ...

Checks: close vs 20/50/200-day SMA, SMA stacking, 50 and 200-DMA slope,
distance from the 52-week high, higher highs and higher lows, RSI(14), ATR%.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import indicators as I, market as M  # noqa: E402

DEFAULT = ["NIFTY 50", "NIFTY BANK", "NIFTY FIN SERVICE", "NIFTY MIDCAP SELECT", "NIFTY 500"]

CHECKS = [  # key, weight, description
    ("above_20", 10, "close > 20-DMA"), ("above_50", 15, "close > 50-DMA"),
    ("above_200", 20, "close > 200-DMA"), ("sma20_gt_50", 10, "20-DMA > 50-DMA"),
    ("sma50_gt_200", 15, "50-DMA > 200-DMA"), ("sma50_rising", 10, "50-DMA rising (10 sessions)"),
    ("sma200_rising", 10, "200-DMA rising (20 sessions)"), ("near_high", 5, "within 5% of 52-week high"),
    ("hh_hl", 5, "higher high and higher low (last 20 vs prior 20 sessions)"),
]


def stage(s: float) -> str:
    return ("Strong uptrend" if s >= 80 else "Uptrend" if s >= 60 else "Transition"
            if s >= 40 else "Downtrend" if s >= 20 else "Strong downtrend")


def analyse(rows: list[dict]) -> dict:
    c = M.closes(rows)
    if len(c) < 60:
        raise ValueError(f"need at least 60 sessions, got {len(c)}")
    hi = [float(r["high"]) for r in rows]; lo = [float(r["low"]) for r in rows]
    s20, s50, s200 = I.sma(c, 20), I.sma(c, 50), I.sma(c, 200)
    px = c[-1]
    hh52 = max(hi[-252:]); ll52 = min(lo[-252:])
    a = I.atr(hi, lo, c, 14)[-1]
    sl50 = I.slope_pct(s50, 10); sl200 = I.slope_pct(s200, 20)
    f = {
        "above_20": px > s20[-1], "above_50": px > s50[-1],
        "above_200": s200[-1] is not None and px > s200[-1],
        "sma20_gt_50": s20[-1] > s50[-1],
        "sma50_gt_200": s200[-1] is not None and s50[-1] > s200[-1],
        "sma50_rising": sl50 is not None and sl50 > 0,
        "sma200_rising": sl200 is not None and sl200 > 0,
        "near_high": px >= 0.95 * hh52,
        "hh_hl": len(c) >= 40 and max(hi[-20:]) > max(hi[-40:-20]) and min(lo[-20:]) > min(lo[-40:-20]),
    }
    sc = sum(w for k, w, _ in CHECKS if f[k])
    if s200[-1] is None:  # not enough history: rescale over the checks we could do
        possible = sum(w for k, w, _ in CHECKS if k not in ("above_200", "sma50_gt_200", "sma200_rising"))
        sc = round(100 * sum(w for k, w, _ in CHECKS if f[k] and k not in ("above_200", "sma50_gt_200", "sma200_rising")) / possible)
    r = I.rsi(c, 14)[-1]
    return {
        "date": rows[-1]["date"], "close": round(px, 2), "score": sc, "stage": stage(sc),
        "chg_1d_pct": round((c[-1] / c[-2] - 1) * 100, 2), "chg_1m_pct": round((c[-1] / c[-22] - 1) * 100, 2) if len(c) > 22 else None,
        "sma20": round(s20[-1], 2), "sma50": round(s50[-1], 2), "sma200": round(s200[-1], 2) if s200[-1] else None,
        "pct_from_sma50": round((px / s50[-1] - 1) * 100, 2),
        "pct_from_sma200": round((px / s200[-1] - 1) * 100, 2) if s200[-1] else None,
        "sma50_slope_10d_pct": round(sl50, 2) if sl50 is not None else None,
        "sma200_slope_20d_pct": round(sl200, 2) if sl200 is not None else None,
        "pct_from_52w_high": round((px / hh52 - 1) * 100, 2), "pct_from_52w_low": round((px / ll52 - 1) * 100, 2),
        "rsi14": round(r, 1) if r is not None else None, "atr_pct": round(100 * a / px, 2) if a else None,
        "checks": f,
    }


def run(a) -> dict:
    names = [x.strip() for x in a.indices.split(",")] if a.indices else list(DEFAULT)
    if a.sectors:
        names += [s for s in M.SECTORS if s not in names]
    src = M.source_from_args(a, need_master=a.sectors or bool(a.indices))
    res, errors = [], []
    for n in names:
        try:
            res.append({"index": M.canonical(n), **analyse(src.daily(n, days=420))})
        except Exception as e:
            errors.append(f"{n}: {e}")
    if not res:
        raise SystemExit("ERROR: no index data. " + "; ".join(errors[:3] + src.notes[:2]))
    res.sort(key=lambda r: -r["score"])
    lead = next((r for r in res if r["index"] == "NIFTY 50"), res[0])
    sc = lead["score"]
    return {"as_of": lead["date"], "indices": res,
            "regime": {"score": sc, "label": lead["stage"], "basis": lead["index"],
                       "avg_score_all": round(sum(r["score"] for r in res) / len(res), 1)},
            "errors": errors, "notes": src.notes}


def to_markdown(d: dict) -> str:
    r = d["regime"]
    L = [f"## Trend {d['as_of']}: {r['basis']} **{r['label']}** ({r['score']}/100); average across indices {r['avg_score_all']}", "",
         "| Index | Score | Stage | Close | 1D % | 1M % | vs 50-DMA | vs 200-DMA | 50-DMA slope | From 52w high | RSI |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for x in d["indices"]:
        L.append(f"| {x['index']} | {x['score']} | {x['stage']} | {x['close']:,.2f} | {x['chg_1d_pct']} | {x['chg_1m_pct']} | "
                 f"{x['pct_from_sma50']}% | {x['pct_from_sma200']}% | {x['sma50_slope_10d_pct']}% | {x['pct_from_52w_high']}% | {x['rsi14']} |")
    lead = next(x for x in d["indices"] if x["index"] == r["basis"])
    failed = [desc for k, w, desc in CHECKS if not lead["checks"][k]]
    if failed:
        L += ["", f"{r['basis']} fails: " + "; ".join(failed)]
    if d["errors"] or d["notes"]:
        L += ["", "Notes: " + " | ".join(d["errors"] + d["notes"])]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--indices", help="comma-separated index names")
    p.add_argument("--sectors", action="store_true", help="add the Nifty sector indices")
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
