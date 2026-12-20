#!/usr/bin/env python3
"""Relative strength and rotation of Nifty sector indices against a benchmark.

  sectors.py                                  # 9 core sectors vs Nifty 50
  sectors.py --all --benchmark "NIFTY 500"
  sectors.py --data-dir candles/ --no-dhan --json

For each sector: returns over 1 week, 1, 3 and 6 months, the same relative
to the benchmark, a weighted RS score and rank, and an RRG-style quadrant:
  RS-ratio    = 100 x (sector/benchmark) / its 50-session average
  RS-momentum = 100 x RS-ratio / RS-ratio 10 sessions earlier
  Leading (ratio>100, momentum>100), Weakening (>100, <100),
  Lagging (<100, <100), Improving (<100, >100).
The quadrant trail over the last 4 weeks shows the direction of rotation.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import indicators as I, market as M  # noqa: E402

PERIODS = {"1w": 5, "1m": 21, "3m": 63, "6m": 126}
WEIGHTS = {"1w": 0.1, "1m": 0.3, "3m": 0.4, "6m": 0.2}


def quadrant(ratio, mom) -> str:
    if ratio is None or mom is None:
        return "n/a"
    if ratio >= 100:
        return "Leading" if mom >= 100 else "Weakening"
    return "Improving" if mom >= 100 else "Lagging"


def rrg(sec: list[float], bench: list[float], n_ratio=50, n_mom=10) -> tuple[list, list]:
    rs = [s / b for s, b in zip(sec, bench)]
    base = I.sma(rs, n_ratio)
    ratio = [100 * r / m if m else None for r, m in zip(rs, base)]
    mom = [None] * len(ratio)
    for i in range(n_mom, len(ratio)):
        if ratio[i] is not None and ratio[i - n_mom]:
            mom[i] = 100 * ratio[i] / ratio[i - n_mom]
    return ratio, mom


def analyse(name: str, sec: list[float], bench: list[float]) -> dict:
    out = {"sector": name, "close": round(sec[-1], 2)}
    rel_score = 0.0
    for k, n in PERIODS.items():
        if len(sec) > n:
            r = (sec[-1] / sec[-1 - n] - 1) * 100
            br = (bench[-1] / bench[-1 - n] - 1) * 100
            out[f"ret_{k}"] = round(r, 2)
            out[f"rel_{k}"] = round(r - br, 2)
            rel_score += WEIGHTS[k] * (r - br)
        else:
            out[f"ret_{k}"] = out[f"rel_{k}"] = None
    ratio, mom = rrg(sec, bench)
    out["rs_ratio"] = round(ratio[-1], 2) if ratio[-1] else None
    out["rs_momentum"] = round(mom[-1], 2) if mom[-1] else None
    out["quadrant"] = quadrant(ratio[-1], mom[-1])
    out["trail"] = [quadrant(ratio[-1 - k], mom[-1 - k]) for k in (20, 15, 10, 5, 0) if len(ratio) > k]
    s50 = I.sma(sec, 50)[-1]
    out["above_50dma"] = s50 is not None and sec[-1] > s50
    out["rs_score"] = round(rel_score, 2)
    return out


def run(a) -> dict:
    names = list(M.SECTORS if a.all else M.CORE_SECTORS)
    if a.sectors:
        names = [x.strip() for x in a.sectors.split(",")]
    src = M.source_from_args(a, need_master=True)
    bench_name = M.canonical(a.benchmark)
    bench = src.daily(bench_name, days=260)
    res, errors = [], []
    for n in names:
        try:
            rows = src.daily(n, days=260)
            dates, s = M.align({"s": rows, "b": bench})
            if len(dates) < 60:
                raise ValueError(f"only {len(dates)} common sessions")
            res.append(analyse(M.canonical(n), s["s"], s["b"]))
        except Exception as e:
            errors.append(f"{n}: {e}")
    if not res:
        raise SystemExit("ERROR: no sector data. " + "; ".join(errors[:3] + src.notes[:2]))
    res.sort(key=lambda r: -r["rs_score"])
    for i, r in enumerate(res, 1):
        r["rank"] = i
    lead = [r["sector"] for r in res if r["quadrant"] == "Leading"]
    improving = [r["sector"] for r in res if r["quadrant"] == "Improving"]
    defensive = {"NIFTY FMCG", "NIFTY PHARMA", "NIFTY HEALTHCARE", "NIFTY IT"}
    cyclical = {"NIFTY BANK", "NIFTY METAL", "NIFTY REALTY", "NIFTY AUTO", "NIFTY PSU BANK",
                "NIFTY ENERGY", "NIFTY FIN SERVICE", "NIFTY PVT BANK", "NIFTY INFRA"}
    top = [r["sector"] for r in res[:3]]
    tone = ("risk-on (cyclicals lead)" if sum(t in cyclical for t in top) >= 2 else
            "defensive (defensives lead)" if sum(t in defensive for t in top) >= 2 else "mixed")
    pct_above = round(100 * sum(r["above_50dma"] for r in res) / len(res), 0)
    score = round(0.6 * pct_above + 0.4 * (100 if tone.startswith("risk-on") else 30 if tone.startswith("def") else 60), 1)
    return {"as_of": bench[-1]["date"], "benchmark": bench_name, "sectors": res,
            "leading": lead, "improving": improving, "tone": tone, "pct_sectors_above_50dma": pct_above,
            "regime": {"score": score, "label": f"{tone}; {pct_above:.0f}% of sectors above 50-DMA"},
            "errors": errors, "notes": src.notes}


def to_markdown(d: dict) -> str:
    L = [f"## Sector rotation {d['as_of']} vs {d['benchmark']}: **{d['tone']}**",
         f"Leading: {', '.join(d['leading']) or 'none'}. Improving: {', '.join(d['improving']) or 'none'}. "
         f"{d['pct_sectors_above_50dma']:.0f}% of sectors above their 50-DMA.", "",
         "| # | Sector | RS score | Quadrant | Trail (4w → now) | 1W rel | 1M rel | 3M rel | 6M rel | >50DMA |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for r in d["sectors"]:
        trail = " → ".join(t[:3] for t in r["trail"])
        L.append(f"| {r['rank']} | {r['sector']} | {r['rs_score']} | {r['quadrant']} | {trail} | {r['rel_1w']} | "
                 f"{r['rel_1m']} | {r['rel_3m']} | {r['rel_6m']} | {'yes' if r['above_50dma'] else 'no'} |")
    L.append("\nRelative returns are percentage points versus the benchmark.")
    if d["errors"] or d["notes"]:
        L += ["", "Notes: " + " | ".join(d["errors"] + d["notes"])]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--benchmark", default="NIFTY 50")
    p.add_argument("--all", action="store_true", help="all 16 sector indices, not just the core 9")
    p.add_argument("--sectors", help="comma-separated list instead")
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
