#!/usr/bin/env python3
"""Entry, stop, targets and size for an NSE swing breakout, after Indian charges.

  plan.py --symbol DIXON --pivot 18450 --stop 17600 --capital 1000000
  plan.py --symbol DIXON --capital 1000000                 # pivot/stop from recent candles
  plan.py --from-vcp vcp.json --capital 1000000 --size-factor 0.75
  plan.py --symbol TCS --pivot 4200 --stop 4050 --capital 500000 --json
  plan.py --symbol DIXON --capital 1000000 --write-plan DIXON  # save as ~/.nse-trading/plan.json

Entry = pivot + --buffer-pct (0.1%). Stop = given, else the lower of the
last 10-session low and entry - 2 x ATR(14), capped at --max-stop-pct (8%).
Shares come from the rupee risk (capital x risk-pct x size-factor) with
delivery charges counted, capped at --max-position-pct of capital and at
--max-adv-pct of the 20-day average traded value.
Targets at 2R and 3R; trail with the 10/21-day EMA after +2R. Chase limit:
skip if price is already more than --max-chase (5%) above the pivot.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import charges as ch, indicators as I, market as M, plan as PL, screen as S  # noqa: E402


def tick_round(x: float, tick: float = 0.05, up: bool = True) -> float:
    f = math.ceil if up else math.floor
    return round(f(round(x / tick, 6)) * tick, 2)


def plan_one(sym: str, a, rows: list[dict] | None, pivot=None, stop=None, master=None) -> dict:
    notes = []
    atr = last_close = adv = None
    if rows:
        hi = [float(r["high"]) for r in rows]; lo = [float(r["low"]) for r in rows]; c = M.closes(rows)
        atr = I.atr(hi, lo, c, 14)[-1]
        last_close = c[-1]
        adv = S.turnover_cr(rows) * 1e7
        if pivot is None:
            pivot = max(hi[-a.pivot_lookback:])
            notes.append(f"pivot = {a.pivot_lookback}-session high")
    if pivot is None:
        raise SystemExit(f"ERROR: {sym}: give --pivot or candles to derive it")
    entry = tick_round(pivot * (1 + a.buffer_pct / 100))
    if stop is None:
        cands = []
        if rows:
            cands.append(min(float(r["low"]) for r in rows[-10:]))
        if atr:
            cands.append(entry - 2 * atr)
        if not cands:
            raise SystemExit(f"ERROR: {sym}: give --stop or candles")
        stop = min(cands)
        notes.append("stop = lower of 10-session low and entry - 2 ATR")
    floor = entry * (1 - a.max_stop_pct / 100)
    if stop < floor:
        notes.append(f"stop raised to the {a.max_stop_pct}% cap (structure stop was {stop:,.2f})")
        stop = floor
    stop = tick_round(stop, up=False)
    if stop >= entry:
        raise SystemExit(f"ERROR: {sym}: stop {stop} is not below entry {entry}")
    rates = ch.load_rates(brokerage_per_order=a.brokerage)
    per_share_cost = ch.round_trip("equity", entry, stop, 100, "long", rates)["total"] / 100
    risk_ps = entry - stop + per_share_cost
    budget = a.capital * a.risk_pct / 100 * a.size_factor
    by_risk = math.floor(budget / risk_ps) if risk_ps > 0 else 0
    by_cap = math.floor(a.capital * a.max_position_pct / 100 / entry)
    caps = {"risk": by_risk, "position cap": by_cap}
    if adv:
        caps["liquidity"] = math.floor(adv * a.max_adv_pct / 100 / entry)
    binding = min(caps, key=caps.get)
    shares = max(0, caps[binding])
    R = entry - stop
    out = {"symbol": sym, "pivot": round(pivot, 2), "entry": entry, "stop": stop,
           "stop_pct": round(100 * (1 - stop / entry), 2), "risk_per_share": round(risk_ps, 2),
           "targets": {"2R": tick_round(entry + 2 * R), "3R": tick_round(entry + 3 * R)},
           "shares": shares, "binding_constraint": binding, "position_rs": round(shares * entry),
           "position_pct": round(100 * shares * entry / a.capital, 1),
           "risk_rs": round(shares * risk_ps), "risk_budget_rs": round(budget),
           "round_trip_charges_at_stop_rs": round(shares * per_share_cost),
           "last_close": round(last_close, 2) if last_close else None,
           "atr14": round(atr, 2) if atr else None,
           "buy_zone": [entry, tick_round(pivot * (1 + a.max_chase / 100), up=False)], "notes": notes}
    if last_close:
        ext = 100 * (last_close / pivot - 1)
        out["pct_vs_pivot"] = round(ext, 2)
        if ext > a.max_chase:
            out["notes"].append(f"already {ext:.1f}% above the pivot: past the buy zone, wait for a new base or pullback")
            out["action"] = "SKIP (extended)"
        elif ext >= 0:
            out["action"] = "IN BUY ZONE"
        else:
            out["action"] = f"WAIT: buy-stop at {entry:,.2f}"
    if shares == 0:
        out["notes"].append("risk budget too small for one share at this stop")
    if master:
        try:
            fut = M.nearest_future(sym, master, M.now_ist().date(), "FUTSTK")
            lot = None
            from nse_core import instruments
            lot = instruments.fno_lot_size(sym, master)
            if lot:
                out["futures"] = {"contract": fut["symbol"], "lot_size": lot,
                                  "lots_for_same_risk": math.floor(budget / (R * lot)) if R else 0}
        except KeyError:
            pass
    return out


def run(a) -> dict:
    src = M.source_from_args(a, need_master=False)
    master = src.master_rows
    plans = []
    if a.from_vcp:
        d = json.loads(Path(a.from_vcp).read_text())
        for x in d.get("vcp", []):
            rows = None
            try:
                rows = src.daily(x["symbol"], days=120)
            except Exception:
                pass
            plans.append(plan_one(x["symbol"], a, rows, x.get("pivot"), x.get("stop"), master))
    else:
        if not a.symbol:
            raise SystemExit("ERROR: give --symbol or --from-vcp")
        rows = None
        try:
            rows = src.daily(a.symbol, days=120)
        except Exception as e:
            if a.pivot is None or a.stop is None:
                raise SystemExit(f"ERROR: no candles for {a.symbol} ({e}); pass --pivot and --stop")
        plans.append(plan_one(a.symbol.upper(), a, rows, a.pivot, a.stop, master))
    total_risk = sum(p["risk_rs"] for p in plans)
    written = write_plan(a, plans) if a.write_plan else None
    return {"plan_written": written, "capital": a.capital, "risk_pct": a.risk_pct, "size_factor": a.size_factor, "plans": plans,
            "total_risk_rs": total_risk, "total_risk_pct": round(100 * total_risk / a.capital, 2),
            "notes": src.notes}


def write_plan(a, plans: list[dict]) -> str:
    """Save one breakout as plan.json (swing, delivery equity, no intraday square-off)."""
    x = next((p for p in plans if p["symbol"] == a.write_plan.upper()), None)
    if not x:
        raise SystemExit(f"ERROR: no plan for {a.write_plan}")
    p = PL.new(x["symbol"], "equity", "long", x["entry"], x["stop"], x["targets"]["2R"],
               created_by="nse-breakout-planner", setup="breakout", status="armed", pivot=x["pivot"],
               targets=x["targets"], buy_zone=x["buy_zone"], futures=x.get("futures"))
    p["square_off"] = None
    PL.add_section(p, "size", {"capital": a.capital, "risk_pct": a.risk_pct, "size_factor": a.size_factor,
                               "lots": x["shares"], "lot_size": 1, "quantity": x["shares"], "risk_rs": x["risk_rs"]},
                   "nse-breakout-planner")
    p["qty"] = x["shares"]
    return str(PL.save(p, a.plan_path))


def to_markdown(d: dict) -> str:
    L = [f"## Breakout plans: capital Rs {d['capital']:,.0f}, risk {d['risk_pct']}% x {d['size_factor']} per trade", ""]
    for p in d["plans"]:
        L += [f"### {p['symbol']}: {p.get('action', '')}",
              f"- Entry (buy-stop) **{p['entry']:,.2f}** (pivot {p['pivot']:,.2f}); buy zone up to {p['buy_zone'][1]:,.2f}",
              f"- Stop **{p['stop']:,.2f}** ({p['stop_pct']}%); targets 2R {p['targets']['2R']:,.2f}, 3R {p['targets']['3R']:,.2f}",
              f"- **{p['shares']} shares** (Rs {p['position_rs']:,.0f}, {p['position_pct']}% of capital), limited by {p['binding_constraint']}; "
              f"risk Rs {p['risk_rs']:,.0f} incl. ~Rs {p['round_trip_charges_at_stop_rs']:,.0f} charges"]
        if p.get("futures"):
            f = p["futures"]
            L.append(f"- F&O stock: {f['contract']}, lot {f['lot_size']}; {f['lots_for_same_risk']} lot(s) fit the same risk")
        L += [f"- {n}" for n in p["notes"]] + [""]
    L.append(f"Total planned risk if all trigger: Rs {d['total_risk_rs']:,.0f} ({d['total_risk_pct']}% of capital).")
    L.append("Manage: sell a third at 2R and move the stop to breakeven; trail the rest under the 10-day EMA "
             "(fast movers) or 21-day EMA; exit if the breakout closes back below the pivot within 3 sessions.")
    if d["notes"]:
        L += ["", "Notes: " + " | ".join(d["notes"])]
    if d.get("plan_written"):
        L += ["", f"Saved plan: {d['plan_written']}. Next: `check.py --plan` (circuit breaker), `journal.py add --plan`."]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--symbol"); p.add_argument("--from-vcp")
    p.add_argument("--pivot", type=float); p.add_argument("--stop", type=float)
    p.add_argument("--capital", type=float, required=True)
    p.add_argument("--risk-pct", type=float, default=1.0)
    p.add_argument("--size-factor", type=float, default=1.0, help="from nse-exposure-coach")
    p.add_argument("--buffer-pct", type=float, default=0.1)
    p.add_argument("--max-stop-pct", type=float, default=8.0)
    p.add_argument("--max-chase", type=float, default=5.0)
    p.add_argument("--max-position-pct", type=float, default=25.0)
    p.add_argument("--max-adv-pct", type=float, default=2.0, help="max %% of 20-day average traded value")
    p.add_argument("--pivot-lookback", type=int, default=20)
    p.add_argument("--brokerage", type=float)
    p.add_argument("--write-plan", metavar="SYMBOL", help="save this symbol's plan as plan.json for the other skills")
    p.add_argument("--plan-path", help="where to save it (default ~/.nse-trading/plans/<id>.json + plan.json)")
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
