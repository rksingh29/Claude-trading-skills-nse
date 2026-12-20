#!/usr/bin/env python3
"""Summarise an option chain: ATM, ATM IV, straddle and expected move,
PCR, max pain, OI walls, OI build-up and IV skew.

  chain_stats.py --chain nifty_chain.csv [--underlying NIFTY] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import greeks, io  # noqa: E402


def strike_step(strikes: list[float]) -> float:
    diffs = sorted({round(b - a, 2) for a, b in zip(strikes, strikes[1:]) if b > a})
    return diffs[0] if diffs else 50.0


def stats(chain: dict, now=None) -> dict:
    rows = chain["rows"]
    spot = chain["spot"]
    strikes = sorted({r["strike"] for r in rows})
    if not strikes:
        raise SystemExit("chain has no strikes")
    if not spot:
        # infer spot from put-call parity at the strike with the smallest |C - P|
        best = None
        for k in strikes:
            c = next((r["ltp"] for r in rows if r["strike"] == k and r["option_type"] == "CE"), None)
            pu = next((r["ltp"] for r in rows if r["strike"] == k and r["option_type"] == "PE"), None)
            if c is not None and pu is not None and (best is None or abs(c - pu) < best[0]):
                best = (abs(c - pu), k + c - pu)
        spot = best[1]
    step = strike_step(strikes)
    atm = min(strikes, key=lambda k: abs(k - spot))
    get = {(r["strike"], r["option_type"]): r for r in rows}
    ce, pe = get.get((atm, "CE"), {}), get.get((atm, "PE"), {})
    T = greeks.years_to_expiry(chain["expiry"], now) if chain.get("expiry") else 7 / 365
    straddle = (ce.get("ltp") or 0) + (pe.get("ltp") or 0)

    def iv_of(r):
        if r.get("iv"):
            return r["iv"]
        if r.get("ltp"):
            return greeks.implied_vol(r["ltp"], spot, r["strike"], T, opt=r["option_type"])
        return None
    atm_iv_vals = [v for v in (iv_of(ce), iv_of(pe)) if v]
    atm_iv = sum(atm_iv_vals) / len(atm_iv_vals) if atm_iv_vals else None

    oi_ce = sum(r["oi"] or 0 for r in rows if r["option_type"] == "CE")
    oi_pe = sum(r["oi"] or 0 for r in rows if r["option_type"] == "PE")
    vol_ce = sum(r["volume"] or 0 for r in rows if r["option_type"] == "CE")
    vol_pe = sum(r["volume"] or 0 for r in rows if r["option_type"] == "PE")

    # max pain: settlement level that minimises total intrinsic paid to option holders
    def pain(level):
        return sum((r["oi"] or 0) * (max(level - r["strike"], 0) if r["option_type"] == "CE"
                                     else max(r["strike"] - level, 0)) for r in rows)
    max_pain = min(strikes, key=pain)

    def top(opt, key, n=3):
        cand = [r for r in rows if r["option_type"] == opt and r.get(key) is not None]
        return [{"strike": r["strike"], key: r[key]} for r in sorted(cand, key=lambda r: -r[key])[:n]]

    def oi_change(opt, n=3):
        cand = [{"strike": r["strike"], "oi_change": (r["oi"] or 0) - (r["prev_oi"] or 0)}
                for r in rows if r["option_type"] == opt and r.get("prev_oi") is not None]
        return sorted(cand, key=lambda x: -abs(x["oi_change"]))[:n]

    # skew: IV of OTM put vs OTM call ~ 1 expected move away
    em = greeks.expected_move(spot, atm_iv, T) if atm_iv else straddle * 0.8
    k_put = min(strikes, key=lambda k: abs(k - (spot - em)))
    k_call = min(strikes, key=lambda k: abs(k - (spot + em)))
    iv_put, iv_call = iv_of(get.get((k_put, "PE"), {})), iv_of(get.get((k_call, "CE"), {}))

    out = {
        "spot": round(spot, 2), "expiry": chain.get("expiry"), "strike_step": step, "atm": atm,
        "days_to_expiry": round(T * 365, 2),
        "atm_iv_pct": round(100 * atm_iv, 2) if atm_iv else None,
        "atm_straddle": round(straddle, 2),
        "expected_move_1sd": round(em, 1),
        "expected_range": [round(spot - em, 1), round(spot + em, 1)],
        "straddle_range": [round(atm - straddle, 1), round(atm + straddle, 1)],
        "pcr_oi": round(oi_pe / oi_ce, 2) if oi_ce else None,
        "pcr_volume": round(vol_pe / vol_ce, 2) if vol_ce else None,
        "max_pain": max_pain,
        "call_oi_walls": top("CE", "oi"), "put_oi_walls": top("PE", "oi"),
        "call_oi_change": oi_change("CE"), "put_oi_change": oi_change("PE"),
        "skew": {"put_strike": k_put, "put_iv_pct": round(100 * iv_put, 2) if iv_put else None,
                 "call_strike": k_call, "call_iv_pct": round(100 * iv_call, 2) if iv_call else None,
                 "put_minus_call_pct": round(100 * (iv_put - iv_call), 2) if iv_put and iv_call else None},
    }
    out["read"] = interpret(out)
    return out


def interpret(s: dict) -> list[str]:
    notes = []
    if s["pcr_oi"] is not None:
        if s["pcr_oi"] > 1.3:
            notes.append("PCR (OI) above 1.3: heavy put writing, usually read as support below.")
        elif s["pcr_oi"] < 0.7:
            notes.append("PCR (OI) below 0.7: heavy call writing, usually read as a cap above.")
        else:
            notes.append("PCR (OI) is neutral.")
    if s["call_oi_walls"] and s["put_oi_walls"]:
        notes.append(f"Largest call OI at {s['call_oi_walls'][0]['strike']:.0f} (resistance) and put OI at "
                     f"{s['put_oi_walls'][0]['strike']:.0f} (support).")
    notes.append(f"The straddle prices a move to roughly {s['straddle_range'][0]:.0f}-{s['straddle_range'][1]:.0f} by expiry.")
    sk = s["skew"].get("put_minus_call_pct")
    if sk is not None:
        notes.append(f"Put IV minus call IV one expected move out: {sk:+.1f} vol points "
                     + ("(normal downside skew)." if sk > 0 else "(calls priced richer than puts, unusual)."))
    if abs(s["max_pain"] - s["spot"]) > s["strike_step"] * 4:
        notes.append(f"Max pain {s['max_pain']:.0f} is far from spot; it pulls mostly in the last day before expiry, if at all.")
    return notes


def to_markdown(s: dict) -> str:
    cw = ", ".join("%.0f" % w["strike"] for w in s["call_oi_walls"])
    pw = ", ".join("%.0f" % w["strike"] for w in s["put_oi_walls"])
    L = [f"## Option chain: spot {s['spot']}, expiry {s['expiry']} ({s['days_to_expiry']} days)", "",
         "| Metric | Value |", "|---|---|",
         f"| ATM strike | {s['atm']:.0f} |", f"| ATM IV | {s['atm_iv_pct']}% |",
         f"| ATM straddle | {s['atm_straddle']} |",
         f"| Expected move (1 SD) | +/-{s['expected_move_1sd']} -> {s['expected_range'][0]}-{s['expected_range'][1]} |",
         f"| PCR OI / volume | {s['pcr_oi']} / {s['pcr_volume']} |", f"| Max pain | {s['max_pain']:.0f} |",
         f"| Call OI walls | {cw} |",
         f"| Put OI walls | {pw} |",
         f"| Skew (put - call IV) | {s['skew']['put_minus_call_pct']} pts |", "", "**Read**"]
    L += [f"- {n}" for n in s["read"]]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--chain", required=True); p.add_argument("--json", action="store_true")
    p.add_argument("--underlying")
    a = p.parse_args(argv)
    s = stats(io.load_chain(a.chain))
    print(json.dumps(s, indent=2) if a.json else to_markdown(s))
    return s


if __name__ == "__main__":
    main()
