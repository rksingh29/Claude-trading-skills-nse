#!/usr/bin/env python3
"""Risk-based position sizing for NSE: option buying, option selling,
index/stock futures and cash equity, in lots and rupees, after charges.

Examples
  size.py option-buy --underlying NIFTY --entry 120 --stop 85 --capital 500000 --risk-pct 1
  size.py option-sell --underlying NIFTY --premium 60 --stop-premium 120 --margin-per-lot 110000 --capital 1000000
  size.py future --underlying BANKNIFTY --entry 59200 --stop 58900 --capital 800000
  size.py equity --symbol RELIANCE --entry 1480 --stop 1440 --capital 500000 --risk-pct 0.75
  size.py kelly --win-rate 0.42 --avg-win 2.1 --avg-loss 1.0
  size.py plan --capital 500000 --risk-pct 0.5            # size ~/.nse-trading/plan.json and save the result into it
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import charges as ch  # noqa: E402
from nse_core import contracts  # noqa: E402
from nse_core import plan as PL  # noqa: E402


def _lot(args) -> int:
    if getattr(args, "lot_size", None):
        return int(args.lot_size)
    return contracts.spec(args.underlying).lot_size


def _budget(args) -> float:
    return args.capital * args.risk_pct / 100.0


def option_buy(args) -> dict:
    lot = _lot(args)
    rates = ch.load_rates(brokerage_per_order=args.brokerage)
    stop = args.stop if args.stop is not None else 0.0
    if stop >= args.entry:
        raise SystemExit("stop must be below entry for a long option")
    cost_at_stop = ch.option_round_trip(args.entry, stop, lot, rates)["total"]
    risk_per_lot = (args.entry - stop) * lot + cost_at_stop
    budget = _budget(args)
    lots_risk = math.floor(budget / risk_per_lot)
    premium_per_lot = args.entry * lot
    cap_rs = args.capital * args.max_capital_pct / 100.0
    lots_cap = math.floor(cap_rs / premium_per_lot)
    lots = max(0, min(lots_risk, lots_cap, args.max_lots or 10 ** 9))
    out = {
        "mode": "option-buy", "underlying": args.underlying.upper(), "lot_size": lot,
        "entry": args.entry, "stop": stop, "risk_budget_rs": round(budget, 2),
        "risk_per_lot_rs": round(risk_per_lot, 2), "charges_per_lot_at_stop_rs": cost_at_stop,
        "lots_by_risk": lots_risk, "lots_by_capital_cap": lots_cap, "recommended_lots": lots,
        "quantity": lots * lot, "premium_outlay_rs": round(lots * premium_per_lot, 2),
        "max_loss_at_stop_rs": round(lots * risk_per_lot, 2),
        "worst_case_premium_to_zero_rs": round(lots * premium_per_lot, 2),
        "binding_constraint": "risk" if lots_risk <= lots_cap else "capital cap",
    }
    if args.target:
        gain = (args.target - args.entry) * lot - ch.option_round_trip(args.entry, args.target, lot, rates)["total"]
        out["net_reward_per_lot_rs"] = round(gain, 2)
        out["reward_risk"] = round(gain / risk_per_lot, 2)
    if args.stop is None:
        out["warning"] = "No stop given: the full premium is treated as the risk."
    if lots == 0:
        out["warning"] = (f"One lot risks Rs {risk_per_lot:,.0f}, more than the Rs {budget:,.0f} budget "
                          "or the capital cap. Use a tighter stop, a cheaper strike, or skip.")
    return out


def option_sell(args) -> dict:
    lot = _lot(args)
    rates = ch.load_rates(brokerage_per_order=args.brokerage)
    if args.stop_premium <= args.premium:
        raise SystemExit("stop-premium must be above the premium collected for a short option")
    cost = ch.option_round_trip(args.stop_premium, args.premium, lot, rates)["total"]
    risk_per_lot = (args.stop_premium - args.premium) * lot + cost
    budget = _budget(args)
    lots_risk = math.floor(budget / risk_per_lot)
    margin_cap = args.capital * args.max_margin_pct / 100.0
    lots_margin = math.floor(margin_cap / args.margin_per_lot)
    lots = max(0, min(lots_risk, lots_margin, args.max_lots or 10 ** 9))
    return {
        "mode": "option-sell", "underlying": args.underlying.upper(), "lot_size": lot,
        "premium": args.premium, "stop_premium": args.stop_premium,
        "risk_budget_rs": round(budget, 2), "risk_per_lot_rs": round(risk_per_lot, 2),
        "margin_per_lot_rs": args.margin_per_lot, "lots_by_risk": lots_risk,
        "lots_by_margin_cap": lots_margin, "recommended_lots": lots, "quantity": lots * lot,
        "margin_used_rs": round(lots * args.margin_per_lot, 2),
        "max_credit_rs": round(lots * args.premium * lot, 2),
        "max_loss_at_stop_rs": round(lots * risk_per_lot, 2),
        "warning": ("A naked short option has unlimited loss beyond the stop on a gap. "
                    "The stop is a plan, not a guarantee; consider a hedge leg."),
    }


def future(args) -> dict:
    lot = _lot(args)
    rates = ch.load_rates(brokerage_per_order=args.brokerage)
    long_ = args.side == "long"
    dist = (args.entry - args.stop) if long_ else (args.stop - args.entry)
    if dist <= 0:
        raise SystemExit("stop is on the wrong side of entry")
    cost = ch.round_trip("future", args.entry, args.stop, lot, args.side, rates)["total"]
    risk_per_lot = dist * lot + cost
    budget = _budget(args)
    lots_risk = math.floor(budget / risk_per_lot)
    lots = lots_risk
    out = {"mode": "future", "underlying": args.underlying.upper(), "side": args.side, "lot_size": lot,
           "entry": args.entry, "stop": args.stop, "risk_budget_rs": round(budget, 2),
           "risk_per_lot_rs": round(risk_per_lot, 2), "lots_by_risk": lots_risk,
           "notional_per_lot_rs": round(args.entry * lot, 2)}
    if args.margin_per_lot:
        lots_margin = math.floor(args.capital * args.max_margin_pct / 100.0 / args.margin_per_lot)
        lots = min(lots, lots_margin)
        out["lots_by_margin_cap"] = lots_margin
        out["margin_used_rs"] = round(max(lots, 0) * args.margin_per_lot, 2)
    lots = max(0, min(lots, args.max_lots or 10 ** 9))
    out.update(recommended_lots=lots, quantity=lots * lot,
               max_loss_at_stop_rs=round(lots * risk_per_lot, 2),
               notional_rs=round(lots * args.entry * lot, 2),
               leverage_x=round(lots * args.entry * lot / args.capital, 2))
    return out


def equity(args) -> dict:
    rates = ch.load_rates(brokerage_per_order=args.brokerage)
    stop = args.stop
    if args.atr and not stop:
        stop = args.entry - args.atr * args.atr_mult
    if stop is None or stop >= args.entry:
        raise SystemExit("give --stop below entry, or --atr")
    kind = "equity_intraday" if args.intraday else "equity"
    per_share_cost = ch.round_trip(kind, args.entry, stop, 100, "long", rates)["total"] / 100.0
    risk_per_share = args.entry - stop + per_share_cost
    budget = _budget(args)
    sh_risk = math.floor(budget / risk_per_share)
    sh_cap = math.floor(args.capital * args.max_position_pct / 100.0 / args.entry)
    shares = max(0, min(sh_risk, sh_cap))
    return {"mode": "equity", "symbol": (args.symbol or "").upper(), "entry": args.entry,
            "stop": round(stop, 2), "risk_budget_rs": round(budget, 2),
            "risk_per_share_rs": round(risk_per_share, 2), "shares_by_risk": sh_risk,
            "shares_by_position_cap": sh_cap, "recommended_shares": shares,
            "position_value_rs": round(shares * args.entry, 2),
            "position_pct_of_capital": round(100 * shares * args.entry / args.capital, 2),
            "max_loss_at_stop_rs": round(shares * risk_per_share, 2),
            "binding_constraint": "risk" if sh_risk <= sh_cap else "position cap"}


def kelly(args) -> dict:
    p, b = args.win_rate, args.avg_win / args.avg_loss
    f = p - (1 - p) / b
    return {"mode": "kelly", "win_rate": p, "payoff_ratio": round(b, 3),
            "full_kelly_pct": round(100 * f, 2), "half_kelly_pct": round(50 * f, 2),
            "quarter_kelly_pct": round(25 * f, 2),
            "note": ("No positive edge: do not size up." if f <= 0 else
                     "Kelly is the fraction of capital to RISK per trade. Most traders use a quarter "
                     "to half Kelly, because win-rate estimates from short samples are noisy.")}


def plan_size(args) -> dict:
    """Size a plan.json from nse-orb-scanner / nse-breakout-planner and write the result back into it."""
    p = PL.load(args.plan)
    sf = args.size_factor
    if sf is None and isinstance(p.get("risk_check"), dict):
        sf = p["risk_check"].get("size_factor")
    sf = 1.0 if sf is None else float(sf)
    base = dict(capital=args.capital, risk_pct=args.risk_pct * sf, brokerage=args.brokerage,
                underlying=p.get("underlying") or p["symbol"], lot_size=args.lot_size or p.get("lot_size"),
                max_lots=args.max_lots, entry=p["entry"], stop=p["stop"], target=p.get("target"),
                margin_per_lot=args.margin_per_lot, max_margin_pct=args.max_margin_pct, side=p["side"],
                symbol=p["symbol"], atr=None, atr_mult=2.0, max_position_pct=args.max_position_pct,
                max_capital_pct=args.max_capital_pct, intraday=p["instrument"] == "equity_intraday")
    ns = argparse.Namespace(**base)
    inst = p["instrument"]
    note = None
    if inst in ("future", "option") and not ns.lot_size:
        try:
            contracts.spec(ns.underlying)
        except KeyError:
            raise SystemExit(f"{ns.underlying} is not an index: pass --lot-size for stock F&O")
    if inst == "future":
        out = future(ns)
    elif inst == "option" and p["side"] == "long":
        out = option_buy(ns)
    elif inst == "option":
        if not args.margin_per_lot:
            lot = int(ns.lot_size or contracts.spec(ns.underlying).lot_size)
            if p.get("spread"):
                # a hedged spread blocks about its maximum loss
                ns.margin_per_lot = round(float(p["spread"]["max_loss_per_unit"]) * lot * 1.2, 2)
                note = "Margin per lot estimated from the spread's maximum loss; Dhan's figure may differ."
            elif (p.get("underlying_levels") or {}).get("spot"):
                ns.margin_per_lot = round(float(p["underlying_levels"]["spot"]) * lot * 0.12, 2)
                note = ("Margin per lot estimated at 12% of the contract value; pass --margin-per-lot from Dhan's "
                        "margin calculator for the exact figure.")
            else:
                raise SystemExit("a short option plan needs --margin-per-lot (from Dhan's margin calculator)")
        ns.premium, ns.stop_premium = p["entry"], p["stop"]
        out = option_sell(ns)
        if p.get("spread"):
            out["mode"] = "spread-sell"
            out["warning"] = (f"Hedged credit spread: the most it can lose is Rs {p['spread']['max_loss_per_lot_rs']:,.0f} "
                              "per lot (width minus credit), even on a gap.")
    else:
        if p["side"] == "short":
            if inst == "equity":
                raise SystemExit("short delivery equity is not possible in the cash market; use futures")
            ns.stop = 2 * p["entry"] - p["stop"]  # mirror: same distance, so the same share count
            note = "Short intraday equity sized as the mirror-image long (same stop distance)."
        out = equity(ns)
        out["recommended_lots"] = out["recommended_shares"]
        out["quantity"] = out["recommended_shares"]
        out["lot_size"] = 1
    if note:
        out["note"] = note
    out["mode"] = f"plan:{out['mode']}"
    out["size_factor"] = sf
    size = {"capital": args.capital, "risk_pct": round(args.risk_pct * sf, 4), "size_factor": sf,
            "lots": out["recommended_lots"], "lot_size": out.get("lot_size", 1), "quantity": out["quantity"],
            "risk_rs": out.get("max_loss_at_stop_rs")}
    PL.add_section(p, "size", size, "nse-position-sizer")
    p["qty"] = out["quantity"]; p["lots"] = out["recommended_lots"]
    if args.write:
        out["plan_written"] = str(PL.save(p, args.plan))
    out["plan_id"] = p.get("id")
    return out


def to_markdown(d: dict) -> str:
    lines = [f"## Position size: {d['mode']}", "", "| Item | Value |", "|---|---|"]
    for k, v in d.items():
        if k == "mode":
            continue
        if isinstance(v, float) and k.endswith("_rs"):
            v = f"Rs {v:,.2f}"
        lines.append(f"| {k.replace('_', ' ')} | {v} |")
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, fno=True):
        sp.add_argument("--capital", type=float, required=True, help="trading capital in Rs")
        sp.add_argument("--risk-pct", type=float, default=1.0, help="%% of capital risked (default 1)")
        sp.add_argument("--brokerage", type=float, default=None, help="Rs per executed order (default 20)")
        sp.add_argument("--json", action="store_true")
        if fno:
            sp.add_argument("--underlying", required=True, help="NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX or a stock")
            sp.add_argument("--lot-size", type=int, help="override lot size (required for stock F&O)")
            sp.add_argument("--max-lots", type=int)

    a = sub.add_parser("option-buy"); common(a)
    a.add_argument("--entry", type=float, required=True); a.add_argument("--stop", type=float)
    a.add_argument("--target", type=float)
    a.add_argument("--max-capital-pct", type=float, default=10.0, help="max premium outlay %% (default 10)")
    a.set_defaults(fn=option_buy)

    s = sub.add_parser("option-sell"); common(s)
    s.add_argument("--premium", type=float, required=True); s.add_argument("--stop-premium", type=float, required=True)
    s.add_argument("--margin-per-lot", type=float, required=True, help="from Dhan's margin calculator")
    s.add_argument("--max-margin-pct", type=float, default=50.0)
    s.set_defaults(fn=option_sell)

    f = sub.add_parser("future"); common(f)
    f.add_argument("--entry", type=float, required=True); f.add_argument("--stop", type=float, required=True)
    f.add_argument("--side", choices=["long", "short"], default="long")
    f.add_argument("--margin-per-lot", type=float); f.add_argument("--max-margin-pct", type=float, default=50.0)
    f.set_defaults(fn=future)

    e = sub.add_parser("equity"); common(e, fno=False)
    e.add_argument("--symbol"); e.add_argument("--entry", type=float, required=True)
    e.add_argument("--stop", type=float); e.add_argument("--atr", type=float)
    e.add_argument("--atr-mult", type=float, default=2.0)
    e.add_argument("--max-position-pct", type=float, default=20.0)
    e.add_argument("--intraday", action="store_true")
    e.set_defaults(fn=equity)

    k = sub.add_parser("kelly")
    k.add_argument("--win-rate", type=float, required=True); k.add_argument("--avg-win", type=float, required=True)
    k.add_argument("--avg-loss", type=float, required=True); k.add_argument("--json", action="store_true")
    k.set_defaults(fn=kelly)

    pl = sub.add_parser("plan", help="size a plan.json and save the size into it")
    pl.add_argument("--plan", help="plan file (default ~/.nse-trading/plan.json)")
    pl.add_argument("--capital", type=float, required=True); pl.add_argument("--risk-pct", type=float, default=1.0)
    pl.add_argument("--size-factor", type=float, help="multiply risk (default: the plan's risk_check, else 1)")
    pl.add_argument("--brokerage", type=float); pl.add_argument("--lot-size", type=int); pl.add_argument("--max-lots", type=int)
    pl.add_argument("--margin-per-lot", type=float); pl.add_argument("--max-margin-pct", type=float, default=50.0)
    pl.add_argument("--max-capital-pct", type=float, default=10.0); pl.add_argument("--max-position-pct", type=float, default=20.0)
    pl.add_argument("--no-write", dest="write", action="store_false", help="don't save the size into the plan")
    pl.add_argument("--json", action="store_true")
    pl.set_defaults(fn=plan_size)

    args = p.parse_args(argv)
    if getattr(args, "underlying", None):
        try:
            contracts.spec(args.underlying)
        except KeyError:
            if not args.lot_size:
                raise SystemExit(f"{args.underlying} is not an index: pass --lot-size for stock F&O")
    out = args.fn(args)
    print(json.dumps(out, indent=2) if args.json else to_markdown(out))
    return out


if __name__ == "__main__":
    main()
