#!/usr/bin/env python3
"""Turn an index plan.json (from nse-orb-scanner or nse-breakout-planner) into an option plan.

  option_plan.py --from-plan                       # buy: long -> buy CE, short -> buy PE, ATM
  option_plan.py --from-plan --strike itm1 --expiry next
  option_plan.py --from-plan --mode sell           # intraday naked sell: long -> sell PE, short -> sell CE
  option_plan.py --from-plan --mode spread --wing 2   # credit spread (sell + bought wing): may be held overnight
  option_plan.py --from-plan --chain nifty.csv     # offline, from a saved chain CSV

Modes
  buy     premium stop/target from the index levels; intraday (15:15 square-off).
  sell    naked short, INTRADAY ONLY: squared off at 15:15, never carried overnight.
          Stop = premium the index stop maps to, never above (1 + --max-sell-loss-pct/100) x premium.
  spread  sell the strike and buy --wing strikes further out. Net credit is the entry; stop at
          --spread-stop-x times the credit, target keeps --spread-take-pct of it. Hedged, so it is not squared
          off at 15:15 and can be held overnight; the exit manager closes it on expiry day after 14:30.

The signal stays on the index: the plan's index stop and target are moved onto the option premium with the
chain's delta and gamma (premium change ~ delta*move + gamma*move^2/2), measured from the live spot. The
premium stop is never looser than --max-premium-loss-pct of the entry, so a buyer is not stopped out only
by time decay. Writes the option plan back to ~/.nse-trading/plan.json (the index plan stays in plans/).

Expiry: auto (default) takes the nearest expiry unless it is today, then the next one: buying on expiry day
is mostly a bet against time decay. Strike: atm, itm1, itm2 or otm1 (steps along the chain's strikes).
Analysis only: it places no orders.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import contracts, io  # noqa: E402
from nse_core import plan as PL  # noqa: E402
from nse_core.greeks import bs_greeks, years_to_expiry  # noqa: E402
from nse_core.timeutil import now_ist  # noqa: E402

STRIKE_STEPS = {"itm2": -2, "itm1": -1, "atm": 0, "otm1": 1}


def tick(x: float) -> float:
    return round(round(x / 0.05) * 0.05, 2)


def pick_expiry(expiries: list[str], mode: str, today: date) -> str:
    exps = sorted(expiries)
    if not exps:
        raise SystemExit("ERROR: no option expiries listed for this underlying")
    if mode == "nearest":
        return exps[0]
    if mode == "next":
        return exps[1] if len(exps) > 1 else exps[0]
    if mode == "auto":
        later = [e for e in exps if e > today.isoformat()]
        return later[0] if later else exps[0]
    return mode


def pick_strike(rows: list[dict], spot: float, opt: str, how: str) -> dict:
    legs = sorted((r for r in rows if r.get("option_type") == opt and r.get("ltp")), key=lambda r: r["strike"])
    if not legs:
        raise SystemExit(f"ERROR: the chain has no priced {opt} strikes")
    atm_i = min(range(len(legs)), key=lambda i: abs(legs[i]["strike"] - spot))
    step = STRIKE_STEPS[how]
    # ITM for a call is a lower strike; for a put a higher one
    i = atm_i + (step if opt == "CE" else -step)
    return legs[max(0, min(len(legs) - 1, i))]


def _leg(chain_rows, strike, opt):
    return next((r for r in chain_rows if r.get("option_type") == opt and r["strike"] == strike and r.get("ltp")), None)


def _greeks(leg, spot, chain, now):
    delta, gamma = leg.get("delta"), leg.get("gamma")
    if delta in (None, 0) and leg.get("iv"):
        g = bs_greeks(spot, leg["strike"], years_to_expiry(chain["expiry"], now), float(leg["iv"]), opt=leg["option_type"])
        delta, gamma = g["delta"], g["gamma"]
    if delta in (None, 0):
        raise SystemExit("ERROR: the chain has no delta or IV for this strike, so the premium levels can't be set")
    return abs(float(delta)), abs(float(gamma or 0))


def _price(leg, sell: bool) -> float:
    q = leg.get("bid") if sell else leg.get("ask")
    return float(q if q and q > 0 else leg["ltp"])


def _contract(sym, exp, strike, opt):
    return f"{sym} {date.fromisoformat(exp).strftime('%d%b%y').upper()} {int(strike)} {opt}"


def build_sell(p: dict, chain: dict, how: str = "otm1", spread: bool = False, wing: int = 2,
               max_sell_loss_pct: float = 100.0, spread_stop_x: float = 2.0, spread_take_pct: float = 60.0,
               max_hold: int | None = None, now=None) -> dict:
    """Short premium in the signal's direction: long signal -> sell PE, short -> sell CE."""
    now = now or now_ist()
    sym = p["symbol"].upper()
    spec = contracts.spec(sym)
    spot = float(chain["spot"] or p["entry"])
    side = p["side"]
    opt = "PE" if side == "long" else "CE"
    sgn = 1 if side == "long" else -1
    u_stop, u_target = float(p["stop"]), p.get("target")
    d_stop = sgn * (spot - u_stop)
    if d_stop <= 0:
        raise SystemExit(f"ERROR: spot {spot} is already past the index stop {u_stop}: the setup has failed")
    d_target = sgn * (float(u_target) - spot) if u_target is not None else None
    if d_target is not None and d_target <= 0:
        raise SystemExit(f"ERROR: spot {spot} is already past the index target {u_target}: the move is done")
    # the short strike: same naming as buying, from the PE/CE we sell (otm1 = one strike out of the money)
    short = pick_strike(chain["rows"], spot, opt, how)
    exp = str(chain["expiry"])[:10]
    delta, gamma = _greeks(short, spot, chain, now)
    credit_short = _price(short, sell=True)
    extra = {k: p[k] for k in ("time_machine", "order_flow", "opening_range", "entry_time", "cutoff", "status") if p.get(k) is not None}
    common = dict(created_by="nse-options-strategy-advisor", lot_size=spec.lot_size, segment=f"{spec.exchange}_FNO",
                  underlying_levels={"spot": spot, "stop": u_stop, "target": u_target, "signal_side": side},
                  source_plan=p["id"], **extra)
    if not spread:
        mapped = credit_short + delta * d_stop + 0.5 * gamma * d_stop ** 2
        cap = credit_short * (1 + max_sell_loss_pct / 100)
        stop = tick(min(mapped, cap))
        stop_note = "index stop moved onto the premium" if mapped <= cap else \
            f"capped at {max_sell_loss_pct:g}% above the premium"
        target = tick(max(0.05, credit_short - (delta * d_target - 0.5 * gamma * d_target ** 2))) if d_target else None
        if target is not None and target >= credit_short:
            target = tick(credit_short * 0.5)
        contract = _contract(sym, exp, short["strike"], opt)
        q = PL.new(sym, "option", "short", credit_short, stop, target, setup=f"{p.get('setup') or 'signal'}-sell-{opt.lower()}",
                   contract=contract, security_id=str(short.get("security_id")) if short.get("security_id") else None,
                   intraday=True, max_hold_minutes=max_hold,
                   option={"strike": short["strike"], "option_type": opt, "expiry": exp,
                           "security_id": str(short.get("security_id")) if short.get("security_id") else None,
                           "delta": round(delta, 3), "iv": short.get("iv"), "bid": short.get("bid"), "ask": short.get("ask")},
                   **common)
        summary = {"mode": "sell", "contract": contract, "sell": opt, "strike": short["strike"], "entry": credit_short,
                   "stop": stop, "target": target, "stop_note": stop_note, "delta": round(delta, 3),
                   "holding": "intraday only: squared off at 15:15 (a naked short is never carried overnight)",
                   "warning": "Naked short option: a fast move can gap through the stop. Size it small."}
    else:
        legs_sorted = sorted({r["strike"] for r in chain["rows"] if r.get("option_type") == opt and r.get("ltp")})
        i = legs_sorted.index(short["strike"])
        j = i - wing if opt == "PE" else i + wing  # the wing is further out of the money
        if j < 0 or j >= len(legs_sorted):
            raise SystemExit("ERROR: the chain has no strike far enough out for the wing; use a smaller --wing")
        hedge = _leg(chain["rows"], legs_sorted[j], opt)
        debit = _price(hedge, sell=False)
        credit = round(credit_short - debit, 2)
        width = abs(short["strike"] - hedge["strike"])
        if credit <= 0:
            raise SystemExit("ERROR: the spread gives no credit at these prices")
        stop = tick(min(credit * spread_stop_x, width))
        target = tick(max(0.05, credit * (1 - spread_take_pct / 100)))
        contract = f"{_contract(sym, exp, short['strike'], opt)} / {int(hedge['strike'])} {opt} credit spread"
        legs = [{"action": "SELL", "strike": short["strike"], "option_type": opt, "price": credit_short,
                 "security_id": str(short.get("security_id")) if short.get("security_id") else None},
                {"action": "BUY", "strike": hedge["strike"], "option_type": opt, "price": debit,
                 "security_id": str(hedge.get("security_id")) if hedge.get("security_id") else None}]
        q = PL.new(sym, "option", "short", credit, stop, target, setup=f"{p.get('setup') or 'signal'}-spread-{opt.lower()}",
                   contract=contract, intraday=False, hold_overnight=True, legs=legs, max_hold_minutes=max_hold,
                   option={"strike": short["strike"], "option_type": opt, "expiry": exp, "wing_strike": hedge["strike"],
                           "width": width, "delta": round(delta, 3), "structure": "credit_spread"},
                   spread={"width": width, "credit": credit, "max_loss_per_unit": round(width - credit, 2),
                           "max_loss_per_lot_rs": round((width - credit) * spec.lot_size, 2)},
                   **common)
        summary = {"mode": "spread", "contract": contract, "legs": legs, "entry": credit, "stop": stop, "target": target,
                   "width": width, "max_loss_per_lot_rs": round((width - credit) * spec.lot_size, 2),
                   "holding": "hedged: may be held overnight; closed on expiry day after 14:30"}
    q["date"] = p.get("date", q["date"])
    summary.update(expiry=exp, spot=spot, lot_size=spec.lot_size, index_levels={"stop": u_stop, "target": u_target},
                   source_plan=p["id"], risk_per_lot=round((q["stop"] - q["entry"]) * spec.lot_size, 2))
    return {"plan": q, "summary": summary}


def build(p: dict, chain: dict, how: str = "atm", max_loss_pct: float = 40.0, max_hold: int = 120,
          trail_pct: float | None = 20.0, trail_after_pct: float | None = 30.0, now=None) -> dict:
    now = now or now_ist()
    if p["instrument"] == "option":
        raise SystemExit("ERROR: the plan is already an option plan")
    sym = p["symbol"].upper()
    spec = contracts.spec(sym)  # index options only
    spot = float(chain["spot"] or p["entry"])
    side = p["side"]
    opt = "CE" if side == "long" else "PE"
    sgn = 1 if side == "long" else -1
    u_stop, u_target = float(p["stop"]), p.get("target")
    d_stop = sgn * (spot - u_stop)
    if d_stop <= 0:
        raise SystemExit(f"ERROR: spot {spot} is already past the index stop {u_stop}: the setup has failed")
    d_target = sgn * (float(u_target) - spot) if u_target is not None else None
    if d_target is not None and d_target <= 0:
        raise SystemExit(f"ERROR: spot {spot} is already past the index target {u_target}: the move is done")

    leg = pick_strike(chain["rows"], spot, opt, how)
    entry = leg.get("ask") or leg["ltp"]
    entry = float(entry if entry and entry > 0 else leg["ltp"])
    delta, gamma = leg.get("delta"), leg.get("gamma")
    if delta in (None, 0) and leg.get("iv"):
        g = bs_greeks(spot, leg["strike"], years_to_expiry(chain["expiry"], now), float(leg["iv"]), opt=opt)
        delta, gamma = g["delta"], g["gamma"]
    if delta in (None, 0):
        raise SystemExit("ERROR: the chain has no delta or IV for this strike, so the premium levels can't be set")
    delta, gamma = abs(float(delta)), abs(float(gamma or 0))

    mapped_stop = entry - delta * d_stop + 0.5 * gamma * d_stop ** 2
    floor = entry * (1 - max_loss_pct / 100)
    stop = tick(max(mapped_stop, floor, 0.05))
    stop_note = "index stop moved onto the premium" if mapped_stop >= floor else \
        f"capped at {max_loss_pct:g}% of the premium (the index stop maps lower)"
    if stop >= entry:
        raise SystemExit("ERROR: the premium stop is not below the entry; widen --max-premium-loss-pct")
    target = tick(entry + delta * d_target + 0.5 * gamma * d_target ** 2) if d_target is not None else None

    exp = str(chain["expiry"])[:10]
    exp_label = date.fromisoformat(exp).strftime("%d%b%y").upper()
    contract = f"{sym} {exp_label} {int(leg['strike'])} {opt}"
    extra = {k: p[k] for k in ("time_machine", "order_flow", "opening_range", "entry_time", "cutoff", "status") if p.get(k) is not None}
    q = PL.new(sym, "option", "long", entry, stop, target, created_by="nse-options-strategy-advisor",
               segment=f"{spec.exchange}_FNO",
               setup=f"{p.get('setup') or 'signal'}-buy-{opt.lower()}", contract=contract,
               security_id=str(leg.get("security_id")) if leg.get("security_id") else None,
               lot_size=spec.lot_size, max_hold_minutes=max_hold, trail_pct=trail_pct, trail_after_pct=trail_after_pct,
               option={"strike": leg["strike"], "option_type": opt, "expiry": exp,
                       "security_id": str(leg.get("security_id")) if leg.get("security_id") else None,
                       "delta": round(delta, 3), "gamma": round(gamma, 5), "iv": leg.get("iv"),
                       "theta": leg.get("theta"), "bid": leg.get("bid"), "ask": leg.get("ask"), "ltp": leg.get("ltp")},
               underlying_levels={"spot": spot, "stop": u_stop, "target": u_target, "signal_side": side},
               source_plan=p["id"], **extra)
    q["date"] = p.get("date", q["date"])
    out = {"mode": "buy", "contract": contract, "buy": opt, "strike": leg["strike"], "expiry": exp, "spot": spot,
           "entry": entry, "stop": stop, "target": target, "stop_note": stop_note,
           "delta": round(delta, 3), "iv": leg.get("iv"), "lot_size": spec.lot_size,
           "premium_risk_per_lot": round((entry - stop) * spec.lot_size, 2),
           "index_levels": {"stop": u_stop, "target": u_target}, "source_plan": p["id"]}
    return {"plan": q, "summary": out}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from-plan", nargs="?", const="", required=True, help="plan.json (default the latest)")
    ap.add_argument("--mode", choices=["buy", "sell", "spread"], default="buy")
    ap.add_argument("--strike", choices=list(STRIKE_STEPS), help="default atm to buy, otm1 to sell")
    ap.add_argument("--wing", type=int, default=2, help="spread: strikes between the sold and the bought leg")
    ap.add_argument("--max-sell-loss-pct", type=float, default=100.0)
    ap.add_argument("--spread-stop-x", type=float, default=2.0)
    ap.add_argument("--spread-take-pct", type=float, default=60.0)
    ap.add_argument("--expiry", default="auto", help="auto, nearest, next or YYYY-MM-DD")
    ap.add_argument("--chain", help="chain CSV instead of Dhan (from fetch_chain.py)")
    ap.add_argument("--max-premium-loss-pct", type=float, default=40.0)
    ap.add_argument("--max-hold-minutes", type=int, default=120)
    ap.add_argument("--trail-pct", type=float, default=20.0)
    ap.add_argument("--trail-after-pct", type=float, default=30.0)
    ap.add_argument("--plan-path", help="where to write (default ~/.nse-trading/plan.json)")
    ap.add_argument("--dry-run", action="store_true", help="show the option plan without saving it")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    p = PL.load(a.from_plan or None)
    if a.chain:
        chain = io.load_chain(a.chain)
    else:
        from nse_core.dhan_client import DhanClient, DhanError
        try:
            spec = contracts.spec(p["symbol"])
        except KeyError:
            raise SystemExit(f"ERROR: {p['symbol']} is not an index: option plans are for index options")
        try:
            c = DhanClient()
            exp = pick_expiry(c.expiry_list(spec.security_id, "IDX_I"), a.expiry, now_ist().date())
            chain = c.option_chain(spec.security_id, exp, "IDX_I")
        except DhanError as e:
            raise SystemExit(f"ERROR: {e}")
    if p["instrument"] == "option":
        raise SystemExit("ERROR: the plan is already an option plan")
    if a.mode == "buy":
        res = build(p, chain, a.strike or "atm", a.max_premium_loss_pct, a.max_hold_minutes, a.trail_pct,
                    a.trail_after_pct)
    else:
        res = build_sell(p, chain, a.strike or "otm1", a.mode == "spread", a.wing, a.max_sell_loss_pct,
                         a.spread_stop_x, a.spread_take_pct)
    out = res["summary"]
    if not a.dry_run:
        out["plan_written"] = str(PL.save(res["plan"], a.plan_path))
    if a.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        verb = {"buy": "Buy", "sell": "Sell", "spread": "Sell"}[a.mode]
        print(f"{verb} {out['contract']} at {out['entry']} | stop {out['stop']} | target {out['target']}"
              f" | index stop {out['index_levels']['stop']}, target {out['index_levels']['target']}"
              + (f" | {out['holding']}" if out.get("holding") else ""))
    return out


if __name__ == "__main__":
    main()
