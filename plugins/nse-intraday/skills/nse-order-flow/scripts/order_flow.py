#!/usr/bin/env python3
"""Order-flow check for an intraday signal: depth imbalance, estimated volume delta, VWAP and OI.

  order_flow.py --from-plan [PATH] [--write]       # plan's instrument and side (default ~/.nse-trading/plan.json)
  order_flow.py --symbol NIFTY --side long         # index: front-month future; stock: cash (--stock-futures)
  order_flow.py --quote quote.json --bars bars.csv --side long   # offline
Verdict: CONFIRMS / NEUTRAL / AGAINST for the side. Read-only; places no orders.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import intraday as D  # noqa: E402
from nse_core import market as M  # noqa: E402
from nse_core import orderflow as OF  # noqa: E402
from nse_core import plan as PL  # noqa: E402
from nse_core.timeutil import now_ist  # noqa: E402


def instrument_for_plan(p: dict) -> dict:
    """The futures/cash instrument behind a plan (an option plan's signal ran on its source future)."""
    if not p.get("security_id") or p["instrument"] == "option":
        raise SystemExit("ERROR: the plan has no futures or cash security id: run this before converting to options")
    seg = p.get("segment") or ("NSE_EQ" if p["instrument"].startswith("equity") else "NSE_FNO")
    if p["instrument"].startswith("equity"):
        code = "EQUITY"
    else:
        from nse_core import contracts
        try:
            contracts.spec(p["symbol"]); code = "FUTIDX"
        except KeyError:
            code = "FUTSTK"
    return {"security_id": str(p["security_id"]), "segment": seg, "instrument": code,
            "symbol": p.get("contract") or p["symbol"], "kind": "future" if code != "EQUITY" else "equity"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from-plan", nargs="?", const="")
    ap.add_argument("--symbol"); ap.add_argument("--side", choices=["long", "short"])
    ap.add_argument("--stock-futures", action="store_true")
    ap.add_argument("--minutes", type=int, default=15)
    ap.add_argument("--quote", help="offline: a Dhan quote item as JSON")
    ap.add_argument("--bars", help="offline: 1-minute bars CSV (datetime,open,high,low,close,volume[,oi])")
    ap.add_argument("--scrip-master")
    ap.add_argument("--write", action="store_true", help="with --from-plan: save the result in the plan")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    plan = PL.load(a.from_plan or None) if a.from_plan is not None else None
    side = a.side or (plan or {}).get("side")
    if not side:
        ap.error("give --side (or --from-plan)")
    if a.quote or a.bars:
        quote = json.loads(Path(a.quote).read_text()) if a.quote else {}
        bars = D.read_intraday_csv(a.bars) if a.bars else []
        label = Path(a.bars or a.quote).name
    else:
        from nse_core.dhan_client import DhanClient, DhanError
        today = now_ist().date()
        if plan is not None:
            inst = instrument_for_plan(plan)
        elif a.symbol:
            rows, _ = M.ensure_master(a.scrip_master)
            inst = D.resolve_intraday(a.symbol, rows, today, a.stock_futures)
        else:
            ap.error("give --from-plan, --symbol, or --quote/--bars")
        try:
            c = DhanClient()
            quote = c.quote({inst["segment"]: [inst["security_id"]]}).get((inst["segment"], str(inst["security_id"]))) or {}
            bars = c.intraday(inst["security_id"], inst["segment"], inst["instrument"], today.isoformat(),
                              (today + timedelta(days=1)).isoformat(), interval=1, oi=inst["kind"] == "future")
        except DhanError as e:
            raise SystemExit(f"ERROR: {e}")
        label = inst.get("symbol")
    bk, fl = OF.book(quote), OF.bar_delta(bars, a.minutes)
    if not fl.get("bars") and not bk.get("total_buy_qty"):
        raise SystemExit("ERROR: no order book and no 1-minute bars yet (market closed?)")
    v = OF.verdict(side, bk, fl)
    out = {"instrument": label, "side": side, "checked_at": now_ist().isoformat(timespec="seconds"), **v,
           "book": bk, "flow": fl, "minutes": a.minutes}
    if plan is not None and a.write:
        PL.add_section(plan, "order_flow", {k: out[k] for k in ("verdict", "score", "why", "checked_at")}, "nse-order-flow")
        out["plan_written"] = str(PL.save(plan, a.from_plan or None))
    if a.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(f"Order flow for a {side} on {label}: **{v['verdict']}** (score {v['score']:+g})")
        for w in v["why"]:
            print(f"- {w}")
    return out


if __name__ == "__main__":
    main()
