#!/usr/bin/env python3
"""Build and evaluate NSE option strategies on a real chain.

  strategy.py --chain nifty.csv --underlying NIFTY --strategy iron_condor --short-offset 4 --wing 2 --lots 1
  strategy.py --chain nifty.csv --underlying NIFTY --legs "SELL CE 26300, BUY CE 26500, SELL PE 25700, BUY PE 25500"
  strategy.py --chain nifty.csv --underlying NIFTY --compare bull_call_spread,bull_put_spread,long_call --view bullish

Offsets are in strike steps from ATM. Prices use the bid/ask mid when both
exist, otherwise LTP. Reports net premium, max profit/loss, breakevens,
probability of profit at expiry (lognormal at ATM IV), net greeks and charges.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import charges as ch  # noqa: E402
from nse_core import contracts, greeks, io  # noqa: E402
from chain_stats import stats as chain_stats  # noqa: E402

# (action, type, offset_sign, which-offset) ; offset expressed relative to ATM
TEMPLATES = {
    "long_call":        [("BUY", "CE", 0)],
    "long_put":         [("BUY", "PE", 0)],
    "bull_call_spread": [("BUY", "CE", 0), ("SELL", "CE", "+w")],
    "bear_put_spread":  [("BUY", "PE", 0), ("SELL", "PE", "-w")],
    "bull_put_spread":  [("SELL", "PE", "-s"), ("BUY", "PE", "-s-w")],
    "bear_call_spread": [("SELL", "CE", "+s"), ("BUY", "CE", "+s+w")],
    "long_straddle":    [("BUY", "CE", 0), ("BUY", "PE", 0)],
    "short_straddle":   [("SELL", "CE", 0), ("SELL", "PE", 0)],
    "long_strangle":    [("BUY", "CE", "+s"), ("BUY", "PE", "-s")],
    "short_strangle":   [("SELL", "CE", "+s"), ("SELL", "PE", "-s")],
    "iron_condor":      [("SELL", "CE", "+s"), ("BUY", "CE", "+s+w"), ("SELL", "PE", "-s"), ("BUY", "PE", "-s-w")],
    "iron_butterfly":   [("SELL", "CE", 0), ("SELL", "PE", 0), ("BUY", "CE", "+w"), ("BUY", "PE", "-w")],
}
VIEW = {
    "bullish": ["bull_call_spread", "bull_put_spread", "long_call"],
    "bearish": ["bear_put_spread", "bear_call_spread", "long_put"],
    "neutral": ["iron_condor", "iron_butterfly", "short_strangle"],
    "volatile": ["long_straddle", "long_strangle"],
}
UNDEFINED_RISK = {"short_straddle", "short_strangle"}


def _offset(expr, s: int, w: int) -> int:
    if expr == 0:
        return 0
    total = 0
    for sign, sym in re.findall(r"([+-])([sw])", expr):
        total += (1 if sign == "+" else -1) * (s if sym == "s" else w)
    return total


def build_legs(name: str, atm: float, step: float, s: int, w: int) -> list[dict]:
    if name not in TEMPLATES:
        raise SystemExit(f"unknown strategy {name}. Options: {', '.join(TEMPLATES)}")
    return [{"action": act, "type": typ, "strike": atm + _offset(off, s, w) * step, "ratio": 1}
            for act, typ, off in TEMPLATES[name]]


LEG_RE = re.compile(r"(BUY|SELL)\s+(CE|PE)\s+([\d.]+)(?:\s*[xX]\s*(\d+))?", re.I)


def parse_legs(text: str) -> list[dict]:
    legs = []
    for part in text.split(","):
        m = LEG_RE.search(part.strip())
        if not m:
            raise SystemExit(f"cannot parse leg '{part}'. Use e.g. 'SELL CE 26300 x1'")
        legs.append({"action": m[1].upper(), "type": m[2].upper(), "strike": float(m[3]),
                     "ratio": int(m[4] or 1)})
    return legs


def price_legs(legs, chain, T, atm_iv):
    get = {(r["strike"], r["option_type"]): r for r in chain["rows"]}
    S = chain["spot"]
    for leg in legs:
        r = get.get((leg["strike"], leg["type"]))
        if not r:
            raise SystemExit(f"strike {leg['strike']:.0f} {leg['type']} not in chain")
        bid, ask = r.get("bid"), r.get("ask")
        mid = (bid + ask) / 2 if bid and ask and ask >= bid else r.get("ltp")
        if not mid:
            raise SystemExit(f"no price for {leg['strike']:.0f} {leg['type']}")
        iv = r.get("iv") or greeks.implied_vol(mid, S, leg["strike"], T, opt=leg["type"]) or atm_iv
        g = greeks.bs_greeks(S, leg["strike"], T, iv, opt=leg["type"])
        leg.update(price=round(mid, 2), iv=iv, spread=round(ask - bid, 2) if bid and ask else None,
                   oi=r.get("oi"), **{k: g[k] for k in ("delta", "gamma", "theta", "vega")})
    return legs


def payoff_at(legs, level, qty_unit):
    tot = 0.0
    for l in legs:
        intr = max(level - l["strike"], 0) if l["type"] == "CE" else max(l["strike"] - level, 0)
        sgn = 1 if l["action"] == "BUY" else -1
        tot += sgn * (intr - l["price"]) * l["ratio"]
    return tot * qty_unit


def evaluate(legs, chain, lot, lots, T, atm_iv, rates, name="custom"):
    S = chain["spot"]
    qty = lot * lots
    net = sum((1 if l["action"] == "SELL" else -1) * l["price"] * l["ratio"] for l in legs)  # + credit
    lo, hi = S * 0.80, S * 1.20
    strikes = sorted({l["strike"] for l in legs})
    grid = sorted(set([lo + (hi - lo) * i / 2000 for i in range(2001)] + strikes))
    pnl = [payoff_at(legs, x, qty) for x in grid]
    # breakevens by sign change
    bes = []
    for (x0, p0), (x1, p1) in zip(zip(grid, pnl), zip(grid[1:], pnl[1:])):
        if p0 == 0:
            bes.append(x0)
        elif p0 * p1 < 0:
            bes.append(x0 + (x1 - x0) * (-p0) / (p1 - p0))
    # unbounded?
    net_calls = sum((1 if l["action"] == "BUY" else -1) * l["ratio"] for l in legs if l["type"] == "CE")
    floor_pnl = payoff_at(legs, 0.0, qty)        # index to zero bounds put-side loss
    max_p = max(pnl + [floor_pnl]); max_l = min(pnl + [floor_pnl])
    unl_up_loss = net_calls < 0
    unl_up_gain = net_calls > 0
    # probability of profit: integrate lognormal over profitable grid cells
    pop = 0.0
    if atm_iv:
        cdf = lambda x: 1 - greeks.prob_above(S, x, T, atm_iv)
        for i in range(len(grid) - 1):
            if (pnl[i] + pnl[i + 1]) / 2 > 0:
                pop += cdf(grid[i + 1]) - cdf(grid[i])
        if pnl[0] > 0:
            pop += cdf(grid[0])
        if pnl[-1] > 0:
            pop += 1 - cdf(grid[-1])
    # charges: open now + close at same prices (conservative round trip estimate)
    cost = 0.0
    for l in legs:
        q = qty * l["ratio"]
        cost += ch.option_round_trip(l["price"], l["price"], q, rates)["total"]
    sg = lambda k: sum((1 if l["action"] == "BUY" else -1) * l[k] * l["ratio"] for l in legs) * qty
    res = {
        "strategy": name, "spot": S, "expiry": chain.get("expiry"), "lots": lots, "lot_size": lot,
        "legs": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in l.items()} for l in legs],
        "net_premium_per_unit": round(net, 2),
        "net_premium_rs": round(net * qty, 2), "credit_or_debit": "credit" if net > 0 else "debit",
        "max_profit_rs": "unlimited" if unl_up_gain else round(max_p, 2),
        "max_loss_rs": "unlimited" if unl_up_loss else round(max_l, 2),
        "loss_at_minus_20pct_rs": round(pnl[0], 2), "pnl_at_plus_20pct_rs": round(pnl[-1], 2),
        "breakevens": [round(b, 1) for b in bes],
        "pop_pct": round(100 * pop, 1) if atm_iv else None,
        "net_delta": round(sg("delta"), 2), "net_gamma": round(sg("gamma"), 4),
        "net_theta_rs_per_day": round(sg("theta"), 2), "net_vega_rs_per_vol_pt": round(sg("vega"), 2),
        "est_round_trip_charges_rs": round(cost, 2),
    }
    if isinstance(res["max_loss_rs"], float) and res["max_loss_rs"] < 0 and isinstance(res["max_profit_rs"], float):
        res["reward_risk"] = round(res["max_profit_rs"] / -res["max_loss_rs"], 2)
    wide = [l for l in legs if l.get("spread") and l["price"] and l["spread"] / l["price"] > 0.05]
    res["warnings"] = []
    if wide:
        res["warnings"].append("Wide bid-ask (>5% of price) on: " + ", ".join(
            f"{l['action']} {l['strike']:.0f}{l['type']}" for l in wide))
    if name in UNDEFINED_RISK or res["max_loss_rs"] == "unlimited":
        res["warnings"].append("Undefined risk: a gap can exceed any stop. Consider wings (iron condor/fly).")
    if chain.get("expiry") and T * 365 < 1:
        res["warnings"].append("Expiry day: gamma is extreme and theta is mostly gone; size down.")
    return res


def _rs(v, neg=False):
    if isinstance(v, str):
        return v
    return f"Rs {(-v if neg else v):,.0f}"


def to_markdown(r: dict) -> str:
    bes = ", ".join(f"{b:.0f}" for b in r["breakevens"]) or "-"
    L = [f"### {r['strategy']} x{r['lots']} lot(s) (lot {r['lot_size']}), spot {r['spot']}, expiry {r['expiry']}", "",
         "| Leg | Strike | Price | IV | Delta |", "|---|---|---|---|---|"]
    for l in r["legs"]:
        L.append(f"| {l['action']} {l['type']} x{l['ratio']} | {l['strike']:.0f} | {l['price']} | "
                 f"{100 * l['iv']:.1f}% | {l['delta']:+.2f} |")
    L += ["", "| Metric | Value |", "|---|---|",
          f"| Net premium | Rs {r['net_premium_rs']:,.0f} {r['credit_or_debit']} |",
          f"| Max profit | {_rs(r['max_profit_rs'])} |",
          f"| Max loss | {_rs(r['max_loss_rs'], neg=True)} |",
          f"| Breakevens | {bes} |",
          f"| Prob. of profit at expiry | {r['pop_pct']}% |",
          f"| Net delta / theta per day / vega per vol pt | {r['net_delta']} / Rs {r['net_theta_rs_per_day']:,.0f} / Rs {r['net_vega_rs_per_vol_pt']:,.0f} |",
          f"| Est. round-trip charges | Rs {r['est_round_trip_charges_rs']:,.0f} |"]
    if "reward_risk" in r:
        L.append(f"| Reward : risk | {r['reward_risk']} |")
    L += [f"- WARNING: {w}" for w in r["warnings"]]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--chain", required=True); p.add_argument("--underlying", default="NIFTY")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--strategy"); g.add_argument("--legs"); g.add_argument("--compare")
    g.add_argument("--view", choices=list(VIEW))
    p.add_argument("--short-offset", type=int, default=3, help="strike steps from ATM for short legs")
    p.add_argument("--wing", type=int, default=2, help="strike steps for spread width / wings")
    p.add_argument("--lots", type=int, default=1); p.add_argument("--lot-size", type=int)
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)

    chain = io.load_chain(a.chain)
    s = chain_stats(chain)
    chain["spot"] = s["spot"]
    T = greeks.years_to_expiry(chain["expiry"]) if chain.get("expiry") else 7 / 365
    atm_iv = (s["atm_iv_pct"] or 13) / 100
    try:
        lot = a.lot_size or contracts.spec(a.underlying).lot_size
    except KeyError:
        raise SystemExit("pass --lot-size for a non-index underlying")
    rates = ch.load_rates()

    names = ([a.strategy] if a.strategy else a.compare.split(",") if a.compare
             else VIEW[a.view] if a.view else [])
    results = []
    if a.legs:
        legs = price_legs(parse_legs(a.legs), chain, T, atm_iv)
        results.append(evaluate(legs, chain, lot, a.lots, T, atm_iv, rates))
    for n in names:
        n = n.strip()
        legs = price_legs(build_legs(n, s["atm"], s["strike_step"], a.short_offset, a.wing), chain, T, atm_iv)
        results.append(evaluate(legs, chain, lot, a.lots, T, atm_iv, rates, n))
    if a.json:
        print(json.dumps(results if len(results) > 1 else results[0], indent=2))
    else:
        print(f"Chain: ATM {s['atm']:.0f}, ATM IV {s['atm_iv_pct']}%, expected move +/-{s['expected_move_1sd']}\n")
        print("\n\n".join(to_markdown(r) for r in results))
        if len(results) > 1:
            print("\n#### Side by side\n| Strategy | Net Rs | Max profit | Max loss | PoP | Theta/day |\n|---|---|---|---|---|---|")
            for r in results:
                print(f"| {r['strategy']} | {r['net_premium_rs']:,.0f} | {_rs(r['max_profit_rs'])} | "
                      f"{_rs(r['max_loss_rs'], neg=True)} | "
                      f"{r['pop_pct']}% | {r['net_theta_rs_per_day']:,.0f} |")
    return results


if __name__ == "__main__":
    main()
