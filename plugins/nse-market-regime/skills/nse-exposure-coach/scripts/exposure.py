#!/usr/bin/env python3
"""Combine regime readings into one exposure level and a position-size factor.

  exposure.py --trend trend.json --breadth breadth.json --ftd ftd.json \
              --vix vix.json --flows flows.json --sectors sectors.json \
              [--circuit circuit.json] [--style swing|option-selling|option-buying|intraday]

Each input is the --json output of the matching skill (nse-uptrend-analyzer,
nse-market-breadth, nse-ftd-detector, nse-vix-regime, nse-fii-dii-flows,
nse-sector-rotation, nse-drawdown-circuit-breaker). Missing inputs are
skipped and their weight is spread over the rest. Inputs older than
--max-age-days (3) are flagged as stale.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core.timeutil import now_ist, parse_date  # noqa: E402

WEIGHTS = {"trend": 0.30, "breadth": 0.25, "ftd": 0.15, "vix": 0.15, "flows": 0.10, "sectors": 0.05}

BANDS = [  # min score, exposure range %, size factor, stance
    (70, (80, 100), 1.0, "Offensive: full size on A-grade setups"),
    (55, (60, 80), 0.75, "Constructive: normal trading, be selective"),
    (40, (40, 60), 0.5, "Neutral: half size, take profits faster"),
    (25, (20, 40), 0.25, "Defensive: small, only the best setups"),
    (0, (0, 20), 0.0, "Capital preservation: stay mostly in cash"),
]


def load(path):
    if not path:
        return None
    return json.loads(Path(path).read_text())


def combine(inputs: dict, today: date, max_age: int = 3, style: str = "swing") -> dict:
    used, stale, caps, notes = {}, [], [], []
    for k, w in WEIGHTS.items():
        d = inputs.get(k)
        if not d or not d.get("regime") or d["regime"].get("score") is None:
            continue
        used[k] = {"score": float(d["regime"]["score"]), "label": d["regime"].get("label"), "weight": w,
                   "as_of": d.get("as_of")}
        if d.get("as_of") and (today - parse_date(d["as_of"])).days > max_age:
            stale.append(f"{k} ({d['as_of']})")
    if not used:
        raise SystemExit("ERROR: no usable inputs. Pass at least one --trend/--breadth/... JSON file.")
    tw = sum(v["weight"] for v in used.values())
    score = sum(v["score"] * v["weight"] for v in used.values()) / tw

    ftd = inputs.get("ftd")
    if ftd and ftd.get("regime"):
        st = ftd["regime"].get("state")
        if st in ("correction", "rally"):
            caps.append((40, "market in correction with no follow-through day yet"))
        if ftd["regime"].get("distribution_warning"):
            caps.append((60, "5+ distribution days in 25 sessions"))
    tr = inputs.get("trend")
    if tr and tr.get("regime", {}).get("score", 100) < 40 and score > 50:
        caps.append((50, "Nifty trend below 40/100"))
    vix = inputs.get("vix")
    if vix and vix.get("spike"):
        caps.append((40, "India VIX spike"))
    for cap, why in caps:
        if score > cap:
            notes.append(f"score capped at {cap} ({why})")
            score = cap
    score = round(score, 1)
    band = next(b for b in BANDS if score >= b[0])
    size = band[2]

    cb = inputs.get("circuit")
    if cb:
        if cb.get("decision") == "HALT":
            size, notes = 0.0, notes + ["circuit breaker HALT: no new trades today, whatever the regime"]
        elif cb.get("size_factor") is not None and cb["size_factor"] < 1:
            size = round(size * cb["size_factor"], 2)
            notes.append(f"circuit breaker {cb.get('decision')}: size x{cb['size_factor']}")

    style_note = None
    ps = (vix or {}).get("regime", {}).get("premium_selling")
    if style == "option-selling":
        mult = {"favourable": 1.0, "neutral": 0.75, "caution": 0.5, "avoid": 0.0}.get(ps, 0.75)
        size = round(size * mult, 2) if mult else 0.0
        style_note = f"option selling: VIX says {ps or 'unknown'} → x{mult}; keep every short leg hedged"
    elif style == "option-buying":
        pct = (vix or {}).get("percentile_1y")
        if pct is not None and pct >= 80:
            size = round(size * 0.5, 2)
            style_note = f"option buying with VIX at the {pct:.0f}th percentile: premiums rich, x0.5 or use debit spreads"
    elif style == "intraday":
        style_note = "intraday: the regime sets bias and size; trade both sides when score is 40-60"

    sec = inputs.get("sectors")
    focus = (sec or {}).get("leading", [])[:3] + [x for x in (sec or {}).get("improving", [])[:2]]
    return {
        "as_of": today.isoformat(), "score": score, "exposure_pct": list(band[1]), "size_factor": size,
        "stance": band[3], "style": style, "style_note": style_note,
        "bias": "long" if score >= 55 else "short/hedged" if score < 30 else "neutral",
        "sector_focus": focus, "inputs": used, "missing": [k for k in WEIGHTS if k not in used],
        "stale": stale, "notes": notes,
        "regime": {"score": score, "label": band[3].split(":")[0]},
    }


def to_markdown(d: dict) -> str:
    lo, hi = d["exposure_pct"]
    L = [f"## Exposure {d['as_of']}: **{lo}-{hi}%**, size factor **x{d['size_factor']}** ({d['score']}/100)",
         f"{d['stance']}. Bias: {d['bias']}.", ""]
    if d["style_note"]:
        L.append(f"- {d['style_note']}")
    for n in d["notes"]:
        L.append(f"- {n}")
    if d["sector_focus"]:
        L.append(f"- Sector focus: {', '.join(d['sector_focus'])}")
    L += ["", "| Input | Score | Weight | Reading |", "|---|---|---|---|"]
    for k, v in d["inputs"].items():
        L.append(f"| {k} | {v['score']:.0f} | {v['weight']:.0%} | {v['label']} |")
    if d["missing"]:
        L.append(f"\nNot provided: {', '.join(d['missing'])} (weights spread over the rest).")
    if d["stale"]:
        L.append(f"Stale inputs: {', '.join(d['stale'])}. Re-run them before relying on this.")
    L.append(f"\nPass the size factor to nse-position-sizer as `--risk-pct <your usual % x {d['size_factor']}>`.")
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for k in list(WEIGHTS) + ["circuit"]:
        p.add_argument(f"--{k}", help=f"{k} JSON")
    p.add_argument("--style", default="swing", choices=["swing", "option-selling", "option-buying", "intraday"])
    p.add_argument("--max-age-days", type=int, default=3)
    p.add_argument("--date")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    inputs = {k: load(getattr(a, k)) for k in list(WEIGHTS) + ["circuit"]}
    today = parse_date(a.date) if a.date else now_ist().date()
    d = combine(inputs, today, a.max_age_days, a.style)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
