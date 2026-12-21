#!/usr/bin/env python3
"""Read-only Dhan portfolio: positions, holdings, funds and today's trades. Places no orders.

  portfolio.py summary [--json]                     # day P&L, open positions, funds, holdings totals
  portfolio.py positions [--write-positions PATH]   # open positions; write nse-exit-manager positions.json
  portfolio.py holdings | funds | trades [--json]
  portfolio.py reconcile [--journal PATH] [--apply] # broker vs nse-trade-journal: unlogged / closed at broker

Offline: --from-json FILE with {"positions": [...], "holdings": [...], "fundlimit": {...}, "trades": [...]}
as Dhan returns them (raw v2 JSON).

--write-positions keeps stops, targets and high-water marks from the open
journal trade (matched by sid:<security_id> tag or by contract) and from the
previous file, so nse-exit-manager can run on it with --live.
--apply closes journal trades that are flat at Dhan at the average exit fill.
It never adds trades on its own: unlogged positions come back with a
journal.py add command that needs your stop.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import journal as J  # noqa: E402
from nse_core import portfolio as P  # noqa: E402
from nse_core.timeutil import now_ist  # noqa: E402

DEFAULT_POSITIONS = Path.home() / ".nse-trading" / "positions.json"


def load(a, what) -> dict:
    if a.from_json:
        raw = json.loads(Path(a.from_json).read_text())
        out = {}
        if "positions" in what:
            out["positions"] = P.normalise_positions(raw.get("positions", []))
        if "holdings" in what:
            out["holdings"] = P.normalise_holdings(raw.get("holdings", []))
        if "funds" in what:
            out["funds"] = P.normalise_funds(raw.get("fundlimit", raw.get("funds", {})))
        if "trades" in what:
            out["trades"] = P.normalise_trades(raw.get("trades", []))
        return out
    from nse_core.dhan_client import DhanClient
    return P.fetch(DhanClient(), what)


def cmd_summary(a):
    d = load(a, ("positions", "holdings", "funds"))
    hold = d["holdings"]
    out = {"as_of": now_ist().isoformat(timespec="seconds"), "day_pnl": P.day_pnl(d["positions"]),
           "open_positions": [p for p in d["positions"] if p["net_qty"]], "funds": d["funds"],
           "holdings": {"count": len(hold), "value": round(sum(h["value"] for h in hold), 2),
                        "pnl": round(sum(h["pnl"] for h in hold), 2)}}
    if a.json:
        return out
    L = [f"## Dhan portfolio {out['as_of'][:16]} IST", "",
         f"Day P&L (gross): Rs {out['day_pnl']['total_rs']:,.0f} (realised {out['day_pnl']['realized_rs']:,.0f}, "
         f"open {out['day_pnl']['unrealized_rs']:,.0f}). Available funds: Rs {d['funds']['available']:,.0f}.", ""]
    if out["open_positions"]:
        L += ["| contract | side | qty | entry | open P&L |", "|---|---|---|---|---|"]
        L += [f"| {p['symbol']} | {p['side']} | {abs(p['net_qty'])} | {p['entry']} | {p['unrealized_pnl']:,.0f} |"
              for p in out["open_positions"]]
    else:
        L.append("No open positions.")
    L += ["", f"Holdings: {len(hold)} stocks, value Rs {out['holdings']['value']:,.0f}, P&L Rs {out['holdings']['pnl']:,.0f}."]
    return out, "\n".join(L)


def cmd_positions(a):
    d = load(a, ("positions",))
    out = {"positions": d["positions"], "day_pnl": P.day_pnl(d["positions"])}
    if a.write_positions is not None:
        path = Path(a.write_positions or DEFAULT_POSITIONS)
        prev = json.loads(path.read_text()) if path.exists() else None
        ex = P.to_exit_positions(d["positions"], J.load(a.journal), prev)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(ex, indent=2))
        out["exit_positions_written"] = str(path)
        out["exit_positions"] = ex
        missing = [p["contract"] for p in ex if p.get("needs_stop")]
        if missing:
            out["warnings"] = [f"no stop known for {', '.join(missing)}: add one in the journal or in {path}"]
    return out


def cmd_simple(key):
    def run(a):
        return {key: load(a, (key,))[key]}
    return run


def cmd_reconcile(a):
    d = load(a, ("positions", "trades"))
    rows = J.load(a.journal)
    rec = P.reconcile(d["positions"], d["trades"], rows)
    if a.apply:
        done = P.apply_reconcile(rec, rows)
        if done:
            J.save(rows, a.journal)
        rec["closed_in_journal"] = done
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    cmds = {"summary": cmd_summary, "positions": cmd_positions, "holdings": cmd_simple("holdings"),
            "funds": cmd_simple("funds"), "trades": cmd_simple("trades"), "reconcile": cmd_reconcile}
    for name, fn in cmds.items():
        sp = sub.add_parser(name)
        sp.add_argument("--from-json", help="raw Dhan JSON instead of calling the API")
        sp.add_argument("--journal", help="journal CSV (default ~/.nse-trading/journal.csv)")
        sp.add_argument("--json", action="store_true")
        sp.set_defaults(fn=fn)
        if name == "positions":
            sp.add_argument("--write-positions", nargs="?", const="",
                            help="write nse-exit-manager positions.json (default ~/.nse-trading/positions.json)")
        if name == "reconcile":
            sp.add_argument("--apply", action="store_true", help="close journal trades that are flat at Dhan")
    a = ap.parse_args(argv)
    res = a.fn(a)
    if isinstance(res, tuple):
        out, md = res
        print(md)
        return out
    print(json.dumps(res, indent=2, default=str))
    return res


if __name__ == "__main__":
    main()
