#!/usr/bin/env python3
"""India VIX regime, VIX vs realised volatility, and the ATM IV term structure.

  vix.py                                        # VIX + Nifty from Dhan
  vix.py --chains near.csv next.csv month.csv   # add term structure from chain CSVs
  vix.py --fetch-chains 3 --underlying NIFTY    # fetch the first 3 expiries from Dhan
  vix.py --data-dir candles/ --no-dhan --json   # INDIA_VIX.csv and NIFTY_50.csv

India VIX is the annualised 30-day implied volatility of Nifty options.
Implied 1-SD move over d trading days = spot x VIX/100 x sqrt(d/252).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import contracts, indicators as I, io, market as M  # noqa: E402
from nse_core.timeutil import parse_date  # noqa: E402

# Bands are a convention, not exchange data; override with --bands.
BANDS = [(11, "Very low (complacent)"), (14, "Low"), (18, "Normal"), (24, "Elevated"), (1e9, "High (stress)")]


def band(v: float, bands=BANDS) -> str:
    return next(lbl for hi, lbl in bands if v < hi)


def atm_iv(chain: dict) -> float | None:
    spot = chain["spot"]
    strikes = sorted({r["strike"] for r in chain["rows"] if r.get("iv")})
    if not spot or not strikes:
        return None
    k = min(strikes, key=lambda s: abs(s - spot))
    ivs = [r["iv"] for r in chain["rows"] if r["strike"] == k and r.get("iv")]
    return 100 * sum(ivs) / len(ivs) if ivs else None


def term_structure(chains: list[dict], as_of: date) -> dict:
    pts = []
    for ch in chains:
        iv = atm_iv(ch)
        if iv is None or not ch.get("expiry"):
            continue
        exp = parse_date(ch["expiry"])
        pts.append({"expiry": exp.isoformat(), "dte": (exp - as_of).days, "atm_iv": round(iv, 2)})
    pts.sort(key=lambda p: p["expiry"])
    shape = None
    if len(pts) >= 2:
        diff = pts[-1]["atm_iv"] - pts[0]["atm_iv"]
        shape = "contango (far > near)" if diff > 0.5 else "backwardation (near > far)" if diff < -0.5 else "flat"
    return {"points": pts, "shape": shape,
            "front_minus_next": round(pts[0]["atm_iv"] - pts[1]["atm_iv"], 2) if len(pts) >= 2 else None}


def analyse(vix_rows, nifty_rows, chains, as_of, bands=BANDS) -> dict:
    v = M.closes(vix_rows)
    if len(v) < 30:
        raise SystemExit(f"ERROR: need 30+ sessions of India VIX, got {len(v)}")
    now = v[-1]
    yr = v[-252:]
    out = {"as_of": vix_rows[-1]["date"], "vix": round(now, 2), "band": band(now, bands),
           "percentile_1y": round(I.percentile_rank(yr, now), 1),
           "chg_1d_pct": round((v[-1] / v[-2] - 1) * 100, 2), "chg_5d_pct": round((v[-1] / v[-6] - 1) * 100, 2),
           "range_52w": [round(min(yr), 2), round(max(yr), 2)], "avg_1y": round(sum(yr) / len(yr), 2),
           "sma10": round(sum(v[-10:]) / 10, 2)}
    out["direction"] = "rising" if now > out["sma10"] * 1.03 else "falling" if now < out["sma10"] * 0.97 else "steady"
    out["spike"] = out["chg_1d_pct"] >= 15 or out["chg_5d_pct"] >= 30
    if nifty_rows:
        c = M.closes(nifty_rows)
        hv = I.realized_vol(c, 20)[-1]
        spot = c[-1]
        out["nifty"] = round(spot, 2)
        out["hv20"] = round(hv, 2) if hv else None
        out["vix_minus_hv20"] = round(now - hv, 2) if hv else None
        out["implied_move"] = {
            f"{d}d": {"pct": round(now * math.sqrt(d / 252), 2), "points": round(spot * now / 100 * math.sqrt(d / 252))}
            for d in (1, 5, 21)}
    out["term_structure"] = term_structure(chains, as_of) if chains else None
    out["regime"] = regime(out)
    return out


def regime(o: dict) -> dict:
    """score: higher = calmer market (for directional exposure);
    premium_selling: favourable / neutral / caution / avoid for short-vol structures."""
    pct = o["percentile_1y"]
    sc = max(0, min(100, 100 - pct))
    if o["band"].startswith("High"):
        sc = min(sc, 25)
    if o["spike"]:
        sc = min(sc, 30)
    ts = (o.get("term_structure") or {}).get("shape") or ""
    vrp = o.get("vix_minus_hv20")
    if o["spike"] or ts.startswith("backwardation"):
        ps = "avoid"
        why = "VIX spiking" if o["spike"] else "term structure inverted (near-dated stress or event)"
    elif pct >= 60 and o["direction"] != "rising" and (vrp is None or vrp > 0):
        ps, why = "favourable", "IV rich versus its year and versus realised volatility, and not rising"
    elif pct <= 20 or (vrp is not None and vrp < 0):
        ps, why = "caution", "IV cheap (low percentile or below realised volatility): little edge selling premium"
    else:
        ps, why = "neutral", "IV near its normal range"
    return {"score": round(sc, 1), "label": f"{o['band']}, {pct:.0f}th percentile, {o['direction']}",
            "premium_selling": ps, "premium_selling_reason": why}


def fetch_chains(underlying: str, n: int, notes: list[str]) -> list[dict]:
    from nse_core.dhan_client import DhanClient, DhanError
    try:
        c = DhanClient()
        sid = contracts.spec(underlying).security_id
        exps = c.expiry_list(sid)[:n]
        return [c.option_chain(sid, e) for e in exps]
    except DhanError as e:
        notes.append(f"chain fetch failed: {e}")
        return []


def run(a) -> dict:
    src = M.source_from_args(a)
    vix_rows = src.daily("INDIA VIX", days=400)
    nifty = []
    try:
        nifty = src.daily("NIFTY 50", days=60)
    except Exception as e:
        src.notes.append(f"Nifty candles unavailable, no realised-vol comparison ({e.__class__.__name__})")
    chains = [io.load_chain(p) for p in (a.chains or [])]
    if a.fetch_chains and not a.no_dhan:
        chains += fetch_chains(a.underlying, a.fetch_chains, src.notes)
    bands = BANDS
    if a.bands:
        cuts = [float(x) for x in a.bands.split(",")]
        bands = list(zip(cuts + [1e9], [lbl for _, lbl in BANDS]))
    as_of = parse_date(vix_rows[-1]["date"])
    d = analyse(vix_rows, nifty, chains, as_of, bands)
    d["notes"] = src.notes
    return d


def to_markdown(d: dict) -> str:
    r = d["regime"]
    L = [f"## India VIX {d['as_of']}: **{d['vix']}**, {r['label']}",
         f"Premium selling: **{r['premium_selling']}**, {r['premium_selling_reason']}.", "",
         f"- 1-day {d['chg_1d_pct']}%, 5-day {d['chg_5d_pct']}%" + (" (**spike**)" if d["spike"] else ""),
         f"- 52-week range {d['range_52w'][0]} to {d['range_52w'][1]}, 1-year average {d['avg_1y']}"]
    if d.get("hv20") is not None:
        L.append(f"- Nifty 20-day realised vol {d['hv20']}%; VIX minus realised {d['vix_minus_hv20']} points")
        m = d["implied_move"]
        L.append(f"- Implied 1-SD Nifty move: 1 day ±{m['1d']['points']} pts ({m['1d']['pct']}%), "
                 f"1 week ±{m['5d']['points']} ({m['5d']['pct']}%), 1 month ±{m['21d']['points']} ({m['21d']['pct']}%)")
    ts = d.get("term_structure")
    if ts and ts["points"]:
        L += ["", f"ATM IV term structure: **{ts['shape'] or 'single expiry'}**", "", "| Expiry | DTE | ATM IV |", "|---|---|---|"]
        L += [f"| {p['expiry']} | {p['dte']} | {p['atm_iv']}% |" for p in ts["points"]]
    if d["notes"]:
        L += ["", "Notes: " + " | ".join(d["notes"])]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--chains", nargs="*", help="chain CSVs (from fetch_chain.py), one per expiry")
    p.add_argument("--fetch-chains", type=int, default=0, help="fetch the first N expiries from Dhan")
    p.add_argument("--underlying", default="NIFTY")
    p.add_argument("--bands", help="four VIX cut-offs, default 11,14,18,24")
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
