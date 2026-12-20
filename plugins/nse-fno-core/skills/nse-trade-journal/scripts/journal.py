#!/usr/bin/env python3
"""NSE trade journal: log trades with their thesis, close them with net P&L
after charges and R-multiple, and review stats and postmortems.

  journal.py add   --underlying NIFTY --instrument option --contract "NIFTY 22DEC26 26000 CE" \
                   --side long --lots 2 --entry 120 --stop 85 --target 190 --setup orb-breakout \
                   --thesis "ORB above 26050 with rising OI on puts"
  journal.py add   --plan [PATH]          # log ~/.nse-trading/plan.json (flags given still override it)
  journal.py close --id 20261220-ab12cd --exit 168 --reason target --mae 104 --mfe 175
  journal.py list  [--status open|closed] [--since 2026-12-01]
  journal.py stats [--since 2026-12-01] [--by setup|underlying|weekday|month]
  journal.py postmortem --id 20261220-ab12cd
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import contracts, journal as J, plan as PL  # noqa: E402
from nse_core.timeutil import IST, parse_date  # noqa: E402


def _now(s=None):
    return (datetime.fromisoformat(s).replace(tzinfo=IST) if s else datetime.now(IST)).isoformat(timespec="seconds")


def _from_plan(a):
    """Fill missing add flags from a plan.json."""
    p = PL.load(a.plan or None)
    if p.get("journal_id"):
        raise SystemExit(f"plan {p['id']} is already journalled as {p['journal_id']}")
    fill = {"underlying": p.get("underlying") or p["symbol"], "instrument": p["instrument"], "side": p["side"],
            "contract": p.get("contract"), "entry": p["entry"], "stop": p["stop"], "target": p.get("target"),
            "setup": p.get("setup"), "qty": (p.get("size") or {}).get("quantity") or p.get("qty"),
            "thesis": p.get("thesis")}
    if p["instrument"] == "option" and not fill["contract"]:
        o = p["option"]
        fill["contract"] = f"{fill['underlying']} {o['expiry']} {o['strike']:g} {o['option_type']}"
    for k, v in fill.items():
        if getattr(a, k, None) in (None, "") and v not in (None, ""):
            setattr(a, k, v)
    tm = p.get("timemachine")
    if tm and not a.notes:
        a.notes = f"time machine {tm.get('verdict')}: {tm['mc'].get('p_target')}% target / {tm['mc'].get('p_stop')}% stop"
    return p


def cmd_add(a):
    p = _from_plan(a) if a.plan is not None else None
    if a.underlying is None or a.entry is None:
        raise SystemExit("give --underlying and --entry, or --plan")
    a.instrument = a.instrument or "option"
    a.side = a.side or "long"
    rows = J.load(a.journal)
    qty = a.qty
    if a.lots:
        lot = a.lot_size or contracts.spec(a.underlying).lot_size
        qty = a.lots * lot
    if not qty:
        raise SystemExit("give --qty or --lots")
    row = {"id": J.new_id(), "status": "open", "opened_at": _now(a.at), "underlying": a.underlying.upper(),
           "instrument": a.instrument, "contract": a.contract or a.underlying.upper(), "side": a.side,
           "qty": qty, "entry": a.entry, "stop": a.stop or "", "target": a.target or "",
           "setup": a.setup or "", "thesis": a.thesis or "", "tags": a.tags or "", "notes": a.notes or ""}
    if a.stop:
        row["risk_rs"] = round(abs(a.entry - a.stop) * qty, 2)
    rows.append(row)
    jp = J.save(rows, a.journal)
    out = {"added": row["id"], "journal": str(jp), "qty": qty, "risk_rs": row.get("risk_rs")}
    if p is not None:
        p["journal_id"] = row["id"]
        p["status"] = "open"
        p.setdefault("history", []).append("nse-trade-journal")
        out["plan_written"] = str(PL.save(p, a.plan or None))
    print(json.dumps(out, indent=2))
    return out


def _find(rows, tid):
    for r in rows:
        if r["id"] == tid:
            return r
    raise SystemExit(f"trade {tid} not found")


def cmd_close(a):
    rows = J.load(a.journal)
    r = _find(rows, a.id)
    if r["status"] == "closed":
        raise SystemExit(f"{a.id} is already closed")
    J.settle(r, a.exit)
    r.update(status="closed", closed_at=_now(a.at), exit_reason=a.reason or "",
             mae=a.mae if a.mae is not None else r.get("mae", ""),
             mfe=a.mfe if a.mfe is not None else r.get("mfe", ""))
    if a.notes:
        r["notes"] = (r.get("notes", "") + " | " + a.notes).strip(" |")
    J.save(rows, a.journal)
    print(json.dumps({k: r[k] for k in ("id", "contract", "gross_pnl", "charges", "net_pnl", "r_multiple")}, indent=2))


def _filter(rows, a):
    out = rows
    if getattr(a, "status", None):
        out = [r for r in out if r["status"] == a.status]
    if getattr(a, "since", None):
        d = parse_date(a.since)
        out = [r for r in out if parse_date(r.get("closed_at") or r["opened_at"]) >= d]
    return out


def cmd_list(a):
    rows = _filter(J.load(a.journal), a)
    print("| id | status | opened | contract | side | qty | entry | stop | exit | net Rs | R |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['id']} | {r['status']} | {r['opened_at'][:16]} | {r['contract']} | {r['side']} | {r['qty']} | "
              f"{r['entry']} | {r.get('stop', '')} | {r.get('exit', '')} | {r.get('net_pnl', '')} | {r.get('r_multiple', '')} |")


def summarise(trades: list[dict]) -> dict:
    pnl = [float(t["net_pnl"]) for t in trades]
    if not pnl:
        return {"trades": 0}
    wins = [x for x in pnl if x > 0]
    losses = [x for x in pnl if x <= 0]
    rs = [float(t["r_multiple"]) for t in trades if t.get("r_multiple") not in ("", None)]
    eq, peak, dd = 0.0, 0.0, 0.0
    for x in pnl:
        eq += x; peak = max(peak, eq); dd = min(dd, eq - peak)
    streak = worst = 0
    for x in pnl:
        streak = streak + 1 if x <= 0 else 0
        worst = max(worst, streak)
    return {
        "trades": len(pnl), "net_pnl_rs": round(sum(pnl), 2),
        "charges_rs": round(sum(J.fnum(t.get("charges"), 0) for t in trades), 2),
        "win_rate_pct": round(100 * len(wins) / len(pnl), 1),
        "avg_win_rs": round(statistics.mean(wins), 2) if wins else 0,
        "avg_loss_rs": round(statistics.mean(losses), 2) if losses else 0,
        "profit_factor": round(sum(wins) / -sum(losses), 2) if losses and sum(losses) < 0 else None,
        "expectancy_rs": round(sum(pnl) / len(pnl), 2),
        "avg_r": round(statistics.mean(rs), 2) if rs else None,
        "max_drawdown_rs": round(dd, 2), "longest_losing_streak": worst,
    }


def cmd_stats(a):
    trades = sorted(J.closed(_filter(J.load(a.journal), a)), key=lambda t: t["closed_at"])
    out = {"overall": summarise(trades)}
    if a.by:
        groups = defaultdict(list)
        for t in trades:
            key = {"setup": t.get("setup") or "(none)", "underlying": t.get("underlying"),
                   "weekday": parse_date(t["opened_at"]).strftime("%a"),
                   "month": t["closed_at"][:7], "exit_reason": t.get("exit_reason") or "(none)"}[a.by]
            groups[key].append(t)
        out["by_" + a.by] = {k: summarise(v) for k, v in sorted(groups.items())}
    print(json.dumps(out, indent=2))
    return out


def cmd_postmortem(a):
    r = _find(J.load(a.journal), a.id)
    if r["status"] != "closed":
        raise SystemExit("postmortem needs a closed trade")
    entry, exit_ = float(r["entry"]), float(r["exit"])
    sign = 1 if r["side"] == "long" else -1
    mae, mfe = J.fnum(r.get("mae")), J.fnum(r.get("mfe"))
    lines = [f"## Postmortem {r['id']}: {r['contract']} ({r['side']})", "",
             f"- Setup: {r.get('setup') or '-'}; thesis: {r.get('thesis') or '-'}",
             f"- Entry {entry} -> exit {exit_} ({r.get('exit_reason') or 'no reason logged'}), qty {r['qty']}",
             f"- Gross Rs {float(r['gross_pnl']):,.0f}, charges Rs {float(r['charges']):,.0f}, "
             f"net Rs {float(r['net_pnl']):,.0f}, R {r.get('r_multiple') or '-'}"]
    if mfe is not None:
        best = sign * (mfe - entry)
        got = sign * (exit_ - entry)
        if best > 0:
            lines.append(f"- Captured {100 * got / best:.0f}% of the best price seen (MFE {mfe}).")
    if mae is not None and r.get("stop"):
        stop = float(r["stop"])
        used = sign * (entry - mae) / (sign * (entry - stop)) if entry != stop else 0
        lines.append(f"- Worst excursion used {100 * used:.0f}% of the stop distance (MAE {mae}).")
    lines += ["", "Questions to answer in notes:",
              "1. Did the entry match the setup's rules, or was it early or late?",
              "2. Was the exit planned (stop, target, time) or discretionary? Why?",
              "3. What would you repeat, and what would you change?"]
    print("\n".join(lines))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--journal", help="journal CSV (default ~/.nse-trading/journal.csv or $NSE_JOURNAL)")
    sub = p.add_subparsers(dest="cmd", required=True)
    ad = sub.add_parser("add")
    ad.add_argument("--plan", nargs="?", const="", help="take the trade from a plan.json (default ~/.nse-trading/plan.json)")
    ad.add_argument("--underlying")
    ad.add_argument("--instrument", choices=["option", "future", "equity", "equity_intraday"])
    ad.add_argument("--contract"); ad.add_argument("--side", choices=["long", "short"])
    ad.add_argument("--qty", type=int); ad.add_argument("--lots", type=int); ad.add_argument("--lot-size", type=int)
    ad.add_argument("--entry", type=float); ad.add_argument("--stop", type=float)
    ad.add_argument("--target", type=float); ad.add_argument("--setup"); ad.add_argument("--thesis")
    ad.add_argument("--tags"); ad.add_argument("--notes"); ad.add_argument("--at", help="ISO time, default now (IST)")
    ad.set_defaults(fn=cmd_add)
    cl = sub.add_parser("close")
    cl.add_argument("--id", required=True); cl.add_argument("--exit", type=float, required=True)
    cl.add_argument("--reason"); cl.add_argument("--mae", type=float); cl.add_argument("--mfe", type=float)
    cl.add_argument("--notes"); cl.add_argument("--at")
    cl.set_defaults(fn=cmd_close)
    ls = sub.add_parser("list"); ls.add_argument("--status", choices=["open", "closed"]); ls.add_argument("--since")
    ls.set_defaults(fn=cmd_list)
    st = sub.add_parser("stats"); st.add_argument("--since")
    st.add_argument("--by", choices=["setup", "underlying", "weekday", "month", "exit_reason"])
    st.set_defaults(fn=cmd_stats)
    pm = sub.add_parser("postmortem"); pm.add_argument("--id", required=True); pm.set_defaults(fn=cmd_postmortem)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    main()
