#!/usr/bin/env python3
"""Evaluate exit rules for open NSE positions. Advises only; places no orders.

  check_exits.py --positions positions.json --quotes quotes.json [--now 2026-12-22T14:40] [--update]
  check_exits.py --positions positions.json --live            # LTP from Dhan by security_id
  check_exits.py --plan [PATH] --ltp 26150 [--update]         # manage ~/.nse-trading/plan.json as one position

positions.json: a list of objects, e.g.
  {"id": "t1", "contract": "NIFTY 22DEC26 26000 CE", "instrument": "option", "side": "long",
   "qty": 130, "entry": 120, "entry_time": "2026-12-22T09:40", "stop": 85, "target": 190,
   "trail_pct": 20, "trail_after_pct": 30, "high_water": 150,
   "spot_invalidation": {"below": 25900}, "max_hold_minutes": 180, "expiry": "2026-12-22",
   "security_id": "40520", "segment": "NSE_FNO", "intraday": true}
A credit spread is one position with "side": "short", "entry": net credit, "intraday": false and
  "legs": [{"action": "SELL", "security_id": "41519"}, {"action": "BUY", "security_id": "41517"}];
  with --live its price is the cost to close (sold legs minus bought legs).
quotes.json: {"t1": 158.5, "SPOT": 26044}  (by position id; SPOT for the underlying)

Rules, first match wins:
  stop, spot_invalidation, target, trailing stop, square-off time (intraday,
  default 15:15), expiry-day cut-off for long options and for spreads (default 14:30),
  max hold time, stale long option losing time value (long option, held over
  half its max hold, still below entry).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import plan as PL  # noqa: E402
from nse_core.timeutil import DEFAULT_SQUARE_OFF, IST, parse_date, parse_hhmm, to_ist  # noqa: E402


def evaluate(pos: dict, ltp: float | None, spot: float | None, now: datetime, cfg: dict) -> dict:
    side = pos.get("side", "long")
    sgn = 1 if side == "long" else -1
    entry = float(pos["entry"])
    res = {"id": pos.get("id"), "contract": pos.get("contract"), "ltp": ltp, "action": "HOLD",
           "reason": "no exit rule triggered", "new_stop": None}
    if ltp is None:
        res.update(action="CHECK", reason="no price for this position")
        return res
    pnl_pts = sgn * (ltp - entry)
    res["pnl_rs"] = round(pnl_pts * float(pos.get("qty", 0)), 2)
    res["pnl_pct"] = round(100 * pnl_pts / entry, 1)

    # trailing high-water (best price in our favour)
    hw = pos.get("high_water")
    hw = float(hw) if hw not in (None, "") else entry
    hw = max(hw, ltp) if side == "long" else min(hw, ltp)
    res["high_water"] = hw

    stop = pos.get("stop")
    stop = float(stop) if stop not in (None, "") else None
    trail_stop = None
    if pos.get("trail_pct") or pos.get("trail_points"):
        armed_pct = float(pos.get("trail_after_pct", 0))
        if sgn * (hw - entry) / entry * 100 >= armed_pct:
            gap = float(pos["trail_points"]) if pos.get("trail_points") else hw * float(pos["trail_pct"]) / 100
            trail_stop = hw - sgn * gap
            if stop is None or sgn * (trail_stop - stop) > 0:
                res["new_stop"] = round(trail_stop, 2)

    def hit(level):
        return level is not None and sgn * (ltp - level) <= 0

    t_now = now.timetz().replace(tzinfo=None)
    entry_time = to_ist(pos["entry_time"]) if pos.get("entry_time") else None
    held_min = (now - entry_time).total_seconds() / 60 if entry_time else None
    is_long_option = pos.get("instrument", "option") == "option" and side == "long"
    expiry_today = pos.get("expiry") and parse_date(pos["expiry"]) == now.date()
    inv = pos.get("spot_invalidation") or {}

    rules = [
        (hit(stop), "EXIT", f"stop {stop} hit"),
        (spot is not None and "below" in inv and spot < float(inv["below"]), "EXIT",
         f"underlying {spot} broke below {inv.get('below')}: thesis invalid"),
        (spot is not None and "above" in inv and spot > float(inv["above"]), "EXIT",
         f"underlying {spot} broke above {inv.get('above')}: thesis invalid"),
        (pos.get("target") not in (None, "") and sgn * (ltp - float(pos["target"])) >= 0, "EXIT",
         f"target {pos.get('target')} reached"),
        (trail_stop is not None and hit(trail_stop), "EXIT",
         f"trailing stop {trail_stop:.2f} hit (high-water {hw})" if trail_stop else ""),
        (pos.get("intraday", True) and t_now >= cfg["square_off"], "EXIT",
         f"intraday square-off time {cfg['square_off'].strftime('%H:%M')}"),
        (is_long_option and expiry_today and t_now >= cfg["expiry_cutoff"], "EXIT",
         f"expiry day after {cfg['expiry_cutoff'].strftime('%H:%M')}: long option time value collapsing"),
        (bool(pos.get("legs")) and expiry_today and t_now >= cfg["expiry_cutoff"], "EXIT",
         f"expiry day after {cfg['expiry_cutoff'].strftime('%H:%M')}: close the spread before settlement"),
        (held_min is not None and pos.get("max_hold_minutes") and held_min >= float(pos["max_hold_minutes"]),
         "EXIT", f"held {held_min:.0f} min, max {pos.get('max_hold_minutes')}" if held_min is not None else ""),
        (is_long_option and held_min is not None and pos.get("max_hold_minutes")
         and held_min >= 0.5 * float(pos["max_hold_minutes"]) and pnl_pts < 0, "TIGHTEN",
         "long option below entry after half the planned hold: theta is working against it"),
    ]
    for cond, action, why in rules:
        if cond:
            res.update(action=action, reason=why)
            break
    if res["action"] == "HOLD" and res["new_stop"]:
        res.update(action="TRAIL", reason=f"raise stop to {res['new_stop']}")
    elif res["action"] == "HOLD" and stop is None:
        res.update(action="SET STOP", reason="no stop for this position: add one in the journal or the positions file")
    return res


def net_price(pos: dict, got: dict) -> float | None:
    """Price of a position: its own LTP, or for a spread the cost to close it (sold legs minus bought legs)."""
    seg = pos.get("segment", "NSE_FNO")
    if pos.get("legs"):
        total = 0.0
        for leg in pos["legs"]:
            q = got.get((seg, str(leg.get("security_id"))))
            if q is None:
                return None
            total += q if leg.get("action", "SELL").upper() == "SELL" else -q
        return round(total, 2)
    return got.get((seg, str(pos.get("security_id"))))


def live_quotes(positions):
    from nse_core.dhan_client import DhanClient
    req = {}
    for p in positions:
        ids = [l.get("security_id") for l in p.get("legs") or []] or [p.get("security_id")]
        for sid in ids:
            if sid:
                req.setdefault(p.get("segment", "NSE_FNO"), []).append(sid)
    got = DhanClient().ltp(req) if req else {}
    return {p["id"]: net_price(p, got) for p in positions}


def position_from_plan(p: dict) -> dict:
    """One exit-manager position from a plan.json."""
    qty = (p.get("size") or {}).get("quantity") or p.get("qty") or 0
    pos = {"id": p["id"], "contract": p.get("contract") or p["symbol"], "instrument": p["instrument"],
           "side": p["side"], "qty": qty, "entry": p["entry"], "stop": (p.get("exit") or {}).get("stop", p["stop"]),
           "target": p.get("target"), "security_id": p.get("security_id"),
           "segment": p.get("segment") or ("NSE_EQ" if p["instrument"].startswith("equity") else "NSE_FNO"),
           "intraday": p.get("intraday", p["instrument"] != "equity"),
           "high_water": (p.get("exit") or {}).get("high_water")}
    if p.get("legs"):
        pos["legs"] = p["legs"]
    if p.get("entry_time"):
        pos["entry_time"] = p["entry_time"] if "T" in str(p["entry_time"]) else f"{p['date']}T{p['entry_time']}"
    for k in ("trail_pct", "trail_after_pct", "max_hold_minutes"):
        if p.get(k) is not None:
            pos[k] = p[k]
    if p["instrument"] == "option":
        pos["expiry"] = p["option"]["expiry"]
        if p["option"].get("security_id"):
            pos["security_id"] = p["option"]["security_id"]
    ul = p.get("underlying_levels")
    if ul:
        pos["spot_invalidation"] = {"below" if ul.get("signal_side", p["side"]) == "long" else "above": ul["stop"]}
    return pos


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--positions")
    ap.add_argument("--plan", nargs="?", const="", help="manage a plan.json (default ~/.nse-trading/plan.json)")
    ap.add_argument("--ltp", type=float, help="price of the plan's instrument (with --plan)")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--quotes", help="JSON {position_id: ltp, 'SPOT': spot}")
    src.add_argument("--live", action="store_true", help="fetch LTP from Dhan by security_id")
    ap.add_argument("--spot", type=float); ap.add_argument("--now", help="ISO time (IST), default now")
    ap.add_argument("--square-off", default=DEFAULT_SQUARE_OFF.strftime("%H:%M"))
    ap.add_argument("--expiry-cutoff", default="14:30")
    ap.add_argument("--update", action="store_true", help="write new high_water/stop back to positions file")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    plan = None
    if a.plan is not None:
        plan = PL.load(a.plan or None)
        positions = [position_from_plan(plan)]
    elif a.positions:
        positions = json.loads(Path(a.positions).read_text())
    else:
        ap.error("give --positions or --plan")
    quotes = json.loads(Path(a.quotes).read_text()) if a.quotes else (live_quotes(positions) if a.live else {})
    if plan is not None and a.ltp is not None:
        quotes[plan["id"]] = a.ltp
    spot = a.spot or quotes.get("SPOT")
    now = to_ist(a.now) if a.now else datetime.now(IST)
    cfg = {"square_off": parse_hhmm(a.square_off), "expiry_cutoff": parse_hhmm(a.expiry_cutoff)}
    results = [evaluate(p, quotes.get(p.get("id")), spot, now, cfg) for p in positions]
    if a.update and plan is not None:
        r = results[0]
        ex = {"checked_at": now.isoformat(timespec="minutes"), "ltp": r["ltp"], "action": r["action"],
              "reason": r["reason"], "high_water": r.get("high_water", positions[0].get("high_water")),
              "stop": r.get("new_stop") or positions[0]["stop"]}
        PL.add_section(plan, "exit", ex, "nse-exit-manager")
        PL.save(plan, a.plan or None)
    elif a.update:
        for p, r in zip(positions, results):
            p["high_water"] = r.get("high_water", p.get("high_water"))
            if r.get("new_stop"):
                p["stop"] = r["new_stop"]
        Path(a.positions).write_text(json.dumps(positions, indent=2))
    if a.json:
        print(json.dumps(results, indent=2))
    else:
        print(f"Exit check at {now.strftime('%Y-%m-%d %H:%M')} IST" + (f", spot {spot}" if spot else ""))
        print("| id | contract | LTP | P&L Rs | action | reason |\n|---|---|---|---|---|---|")
        for r in results:
            print(f"| {r['id']} | {r['contract']} | {r['ltp']} | {r.get('pnl_rs', '')} | **{r['action']}** | {r['reason']} |")
    return results


if __name__ == "__main__":
    main()
