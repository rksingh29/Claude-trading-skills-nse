#!/usr/bin/env python3
"""Weekly performance digest from the NSE trade journal.

  digest.py                         # the week to date (Mon-Fri, IST)
  digest.py --week-of 2026-12-14    # the week containing that date
  digest.py --capital 500000 --risk-pct 1 --max-trades-day 6 --json

Covers: net P&L after charges, trades, win rate, average R, expectancy,
profit factor, best and worst trade, versus the previous 4 weeks; by setup,
underlying and weekday; and process checks (trades with no stop, losses
bigger than 1.2R, risk above budget, overtrading days, revenge trades opened
within 15 minutes of a loss). Ends with next week's expiries.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import contracts, journal as J  # noqa: E402
from nse_core.timeutil import now_ist, parse_date, to_ist  # noqa: E402


def f(x, d=0.0):
    try:
        return float(x) if x not in (None, "", "None") else d
    except ValueError:
        return d


def stats(tr: list[dict]) -> dict:
    if not tr:
        return {"trades": 0, "net": 0.0}
    net = [f(t["net_pnl"]) for t in tr]
    wins = [x for x in net if x > 0]; losses = [x for x in net if x <= 0]
    rs = [f(t["r_multiple"], None) for t in tr if t.get("r_multiple") not in (None, "")]
    return {"trades": len(tr), "net": round(sum(net)), "gross": round(sum(f(t["gross_pnl"]) for t in tr)),
            "charges": round(sum(f(t["charges"]) for t in tr)), "win_rate": round(100 * len(wins) / len(tr), 1),
            "avg_win": round(sum(wins) / len(wins)) if wins else 0, "avg_loss": round(sum(losses) / len(losses)) if losses else 0,
            "profit_factor": round(sum(wins) / -sum(losses), 2) if losses and sum(losses) < 0 else None,
            "avg_r": round(sum(rs) / len(rs), 2) if rs else None, "expectancy": round(sum(net) / len(tr))}


def group(tr, key):
    g = {}
    for t in tr:
        g.setdefault(t.get(key) or "-", []).append(t)
    return {k: stats(v) for k, v in g.items()}


def checks(tr: list[dict], all_rows, capital, risk_pct, max_day) -> list[str]:
    out = []
    no_stop = [t["id"] for t in tr if t.get("stop") in (None, "", "0")]
    if no_stop:
        out.append(f"{len(no_stop)} trade(s) without a stop: {', '.join(no_stop[:5])}")
    big = [t for t in tr if f(t.get("r_multiple"), 0) < -1.2]
    if big:
        out.append(f"{len(big)} loss(es) beyond 1.2R (stop not honoured or gap): " +
                   ", ".join(f"{t['id']} ({f(t['r_multiple']):.1f}R)" for t in big[:5]))
    if capital:
        budget = capital * risk_pct / 100
        over = [t for t in tr if f(t.get("risk_rs")) > budget * 1.1]
        if over:
            out.append(f"{len(over)} trade(s) risked more than Rs {budget:,.0f} ({risk_pct}%)")
    per_day = {}
    for t in tr:
        per_day.setdefault(t["opened_at"][:10], 0)
        per_day[t["opened_at"][:10]] += 1
    od = [d for d, n in per_day.items() if n > max_day]
    if od:
        out.append(f"overtrading: more than {max_day} trades on {', '.join(od)}")
    closed = sorted([t for t in all_rows if t.get("closed_at")], key=lambda t: t["closed_at"])
    rev = []
    for t in tr:
        o = to_ist(t["opened_at"])
        for c in closed:
            ct = to_ist(c["closed_at"])
            if f(c["net_pnl"]) < 0 and timedelta(0) <= o - ct <= timedelta(minutes=15) and c["id"] != t["id"]:
                rev.append(t["id"]); break
    if rev:
        out.append(f"{len(rev)} trade(s) opened within 15 minutes of a loss (possible revenge trades): {', '.join(rev[:5])}")
    if not out:
        out.append("no process breaches found")
    return out


def run(a) -> dict:
    rows = J.load(a.journal)
    ref = parse_date(a.week_of) if a.week_of else now_ist().date()
    start = ref - timedelta(days=ref.weekday())
    end = start + timedelta(days=4)
    closed = J.closed(rows)
    def in_range(t, s, e):
        return s <= parse_date(t["closed_at"]) <= e
    wk = [t for t in closed if in_range(t, start, end)]
    prev = [t for t in closed if in_range(t, start - timedelta(days=28), start - timedelta(days=1))]
    ps = stats(prev)
    ws = stats(wk)
    best = max(wk, key=lambda t: f(t["net_pnl"])) if wk else None
    worst = min(wk, key=lambda t: f(t["net_pnl"])) if wk else None
    nxt = start + timedelta(days=7)
    hol = contracts.load_holidays()
    exps = []
    for sym in ("NIFTY", "BANKNIFTY", "FINNIFTY", "SENSEX"):
        for e in contracts.upcoming_expiries(sym, nxt, 2, hol):
            if e <= nxt + timedelta(days=4):
                exps.append(f"{sym} {e.strftime('%a %d %b')}")
    return {"week": f"{start.isoformat()} to {end.isoformat()}", "week_stats": ws,
            "prev_4w_weekly_avg": {"net": round(ps["net"] / 4) if ps["trades"] else 0, "trades": round(ps["trades"] / 4, 1),
                                   "win_rate": ps.get("win_rate")},
            "best": {"id": best["id"], "contract": best["contract"], "net": round(f(best["net_pnl"])), "setup": best.get("setup")} if best else None,
            "worst": {"id": worst["id"], "contract": worst["contract"], "net": round(f(worst["net_pnl"])), "setup": worst.get("setup")} if worst else None,
            "by_setup": group(wk, "setup"), "by_underlying": group(wk, "underlying"),
            "by_weekday": {k: v for k, v in sorted(
                {d: stats([t for t in wk if parse_date(t["closed_at"]).strftime("%a") == d])
                 for d in ("Mon", "Tue", "Wed", "Thu", "Fri")}.items(), key=lambda kv: ["Mon", "Tue", "Wed", "Thu", "Fri"].index(kv[0]))
                if v["trades"]},
            "process": checks(wk, rows, a.capital, a.risk_pct, a.max_trades_day),
            "open_positions": [t["contract"] for t in rows if t.get("status") == "open"],
            "next_week_expiries": exps, "holidays_loaded": bool(hol)}


def to_markdown(d: dict) -> str:
    w, p = d["week_stats"], d["prev_4w_weekly_avg"]
    if not w["trades"]:
        L = [f"## Week {d['week']}: no closed trades"]
    else:
        L = [f"## Week {d['week']}: **Rs {w['net']:,}** net over {w['trades']} trades",
             f"Win rate {w['win_rate']}%, average R {w['avg_r']}, profit factor {w['profit_factor']}, charges Rs {w['charges']:,} "
             f"({100 * w['charges'] / max(1, abs(w['gross'])):.0f}% of gross). Previous 4 weeks averaged Rs {p['net']:,} a week over {p['trades']} trades.", ""]
        if d["best"]:
            L.append(f"- Best: {d['best']['contract']} ({d['best']['setup']}) Rs {d['best']['net']:,}")
            L.append(f"- Worst: {d['worst']['contract']} ({d['worst']['setup']}) Rs {d['worst']['net']:,}")
        L += ["", "| Setup | Trades | Net Rs | Win % | Avg R |", "|---|---|---|---|---|"]
        for k, v in sorted(d["by_setup"].items(), key=lambda kv: -kv[1]["net"]):
            L.append(f"| {k} | {v['trades']} | {v['net']:,} | {v['win_rate']} | {v['avg_r']} |")
        if d["by_weekday"]:
            L.append("\nBy weekday: " + ", ".join(f"{k} Rs {v['net']:,} ({v['trades']})" for k, v in d["by_weekday"].items()))
    L += ["", "Process:"] + [f"- {x}" for x in d["process"]]
    if d["open_positions"]:
        L.append(f"\nOpen into next week: {', '.join(d['open_positions'])}")
    if d["next_week_expiries"]:
        L.append("Next week's expiries: " + ", ".join(d["next_week_expiries"]) + ("" if d["holidays_loaded"] else " (holidays file not loaded; dates unadjusted)"))
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--journal"); p.add_argument("--week-of")
    p.add_argument("--capital", type=float); p.add_argument("--risk-pct", type=float, default=1.0)
    p.add_argument("--max-trades-day", type=int, default=6)
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
