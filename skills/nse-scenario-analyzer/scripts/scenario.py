#!/usr/bin/env python3
"""What-if P&L for a book of NSE positions under Nifty moves, IV shocks and time decay.

  scenario.py --positions book.csv --spot NIFTY=26000,BANKNIFTY=59000
  scenario.py --positions book.csv --moves -8,-5,-3,-1,0,1,3,5 --iv-shifts -5,0,5,10 --days 2
  scenario.py --positions book.csv --preset budget --json

book.csv columns:
  underlying, type (CE|PE|FUT|EQ), qty (signed: + long, - short, in units not lots),
  strike, expiry (YYYY-MM-DD), entry, iv (% for options), beta (stocks vs Nifty, default 1),
  price (current price; options default to model value at current spot)
Stocks and stock options move by beta x the Nifty move. Bank Nifty moves by
--bank-beta (1.2) x Nifty unless its own move is given with --moves-bank.
Presets: budget, rbi, election, crash (common move/IV combinations to stress).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import greeks as G  # noqa: E402
from nse_core.timeutil import IST, now_ist, parse_date  # noqa: E402

PRESETS = {
    "budget": {"moves": [-4, -2, 0, 2, 4], "iv": [-6, -3, 0], "days": 1,
               "note": "Budget day: IV usually collapses after the speech; moves of 2-4% are common"},
    "rbi": {"moves": [-1.5, -0.75, 0, 0.75, 1.5], "iv": [-2, 0], "days": 1, "note": "RBI policy: moderate moves, small IV crush"},
    "election": {"moves": [-10, -5, -2, 0, 2, 5], "iv": [-10, -5, 0, 5], "days": 1,
                 "note": "Election results: 2024 saw roughly -6% on counting day; IV crushes afterwards"},
    "crash": {"moves": [-15, -10, -7, -5, -3], "iv": [5, 10, 20, 30], "days": 0, "note": "Gap-down stress with a volatility spike"},
}


def load_book(path) -> list[dict]:
    out = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            num = lambda k, d=None: float(r[k]) if r.get(k) not in (None, "") else d
            t = r.get("type", "").upper()
            t = {"CALL": "CE", "PUT": "PE", "FUTURE": "FUT", "FUTURES": "FUT", "STOCK": "EQ", "EQUITY": "EQ"}.get(t, t)
            out.append({"underlying": r["underlying"].upper(), "type": t, "qty": num("qty"), "strike": num("strike"),
                        "expiry": r.get("expiry") or None, "entry": num("entry"), "iv": (num("iv") or 0) / 100,
                        "beta": num("beta", 1.0), "price": num("price")})
    return out


def value(p, S, iv_shift, asof) -> float:
    if p["type"] in ("CE", "PE"):
        T = max(0.0, G.years_to_expiry(p["expiry"], asof))
        return G.bs_price(S, p["strike"], T, max(0.01, p["iv"] + iv_shift / 100), opt=p["type"])
    return S


def run(a) -> dict:
    book = load_book(a.positions)
    spots = {k.strip().upper(): float(v) for k, v in (x.split("=") for x in a.spot.split(","))} if a.spot else {}
    for p in book:
        if p["underlying"] not in spots:
            if p["type"] in ("FUT", "EQ") and p["price"]:
                spots[p["underlying"]] = p["price"]
            else:
                raise SystemExit(f"ERROR: give --spot {p['underlying']}=<price>")
    if a.preset:
        pr = PRESETS[a.preset]
        moves, ivs, days, note = pr["moves"], pr["iv"], pr["days"], pr["note"]
    else:
        moves = [float(x) for x in a.moves.split(",")]
        ivs = [float(x) for x in a.iv_shifts.split(",")]
        days, note = a.days, None
    now = now_ist() if not a.as_of else datetime.combine(parse_date(a.as_of), time(9, 15), tzinfo=IST)
    later = now + timedelta(days=days)
    base = sum(p["qty"] * value(p, spots[p["underlying"]], 0, now) for p in book)
    def beta_of(p):
        u = p["underlying"]
        if u in ("NIFTY", "NIFTY 50"):
            return 1.0
        if u in ("BANKNIFTY", "NIFTY BANK"):
            return a.bank_beta
        return p["beta"]
    grid = []
    for iv in ivs:
        row = {"iv_shift": iv, "pnl": []}
        for m in moves:
            v = sum(p["qty"] * value(p, spots[p["underlying"]] * (1 + beta_of(p) * m / 100), iv, later) for p in book)
            row["pnl"].append(round(v - base))
        grid.append(row)
    greeks = {"delta_rs_per_1pct": 0.0, "vega_rs_per_vol": 0.0, "theta_rs_per_day": 0.0}
    for p in book:
        S = spots[p["underlying"]]
        if p["type"] in ("CE", "PE"):
            T = G.years_to_expiry(p["expiry"], now)
            g = G.bs_greeks(S, p["strike"], T, max(0.01, p["iv"]), opt=p["type"])
            greeks["delta_rs_per_1pct"] += p["qty"] * g["delta"] * S * 0.01 * beta_of(p)
            greeks["vega_rs_per_vol"] += p["qty"] * g["vega"]
            greeks["theta_rs_per_day"] += p["qty"] * g["theta"]
        else:
            greeks["delta_rs_per_1pct"] += p["qty"] * S * 0.01 * beta_of(p)
    flat = [x for r in grid for x in r["pnl"]]
    worst = min(flat); wi = flat.index(worst)
    return {"positions": len(book), "spots": spots, "moves_pct": moves, "days_forward": days, "grid": grid,
            "mark_to_model_now": round(base), "greeks": {k: round(v) for k, v in greeks.items()},
            "worst": {"pnl": worst, "move_pct": moves[wi % len(moves)], "iv_shift": ivs[wi // len(moves)]},
            "best": max(flat), "preset_note": note,
            "naked_short_options": [f"{p['underlying']} {p['strike']:.0f} {p['type']}" for p in book
                                    if p["type"] in ("CE", "PE") and p["qty"] < 0 and not any(
                                        q["type"] == p["type"] and q["qty"] > 0 and q["underlying"] == p["underlying"] for q in book)]}


def to_markdown(d: dict) -> str:
    w = d["worst"]
    L = [f"## Scenario P&L, {d['positions']} positions, {d['days_forward']} day(s) forward",
         f"Worst case **Rs {w['pnl']:,}** (Nifty {w['move_pct']:+}%, IV {w['iv_shift']:+} pts); best Rs {d['best']:,}.",
         f"Now: delta Rs {d['greeks']['delta_rs_per_1pct']:,} per 1% Nifty move, vega Rs {d['greeks']['vega_rs_per_vol']:,} per vol point, "
         f"theta Rs {d['greeks']['theta_rs_per_day']:,} per day."]
    if d["preset_note"]:
        L.append(f"Preset: {d['preset_note']}.")
    L += ["", "| IV shift \\ Nifty move | " + " | ".join(f"{m:+}%" for m in d["moves_pct"]) + " |",
          "|---|" + "---|" * len(d["moves_pct"])]
    for r in d["grid"]:
        L.append(f"| {r['iv_shift']:+} pts | " + " | ".join(f"{x:,}" for x in r["pnl"]) + " |")
    if d["naked_short_options"]:
        L.append(f"\nUnhedged short options: {', '.join(d['naked_short_options'])}. Losses beyond the grid are possible.")
    L.append("\nBlack-Scholes with a flat IV shift per position; real skew, gaps and liquidity make tails worse.")
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--positions", required=True)
    p.add_argument("--spot", help="NIFTY=26000,BANKNIFTY=59000,RELIANCE=1500")
    p.add_argument("--moves", default="-5,-3,-2,-1,0,1,2,3,5")
    p.add_argument("--iv-shifts", default="-3,0,3,6")
    p.add_argument("--days", type=float, default=0)
    p.add_argument("--bank-beta", type=float, default=1.2)
    p.add_argument("--preset", choices=list(PRESETS))
    p.add_argument("--as-of", help="value positions as of 09:15 IST on this date (default now)")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
