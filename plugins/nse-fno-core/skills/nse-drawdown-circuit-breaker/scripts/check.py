#!/usr/bin/env python3
"""Daily go / reduce / halt decision from the trade journal.

  check.py --capital 500000 [--journal PATH] [--date 2026-12-21] [--rules rules.json] [--json]
  check.py --capital 500000 --plan [PATH]     # also check one plan.json against today's budget and save risk_check

Rules (defaults; override with --rules JSON or flags):
  daily_loss_pct 2   weekly_loss_pct 5   monthly_loss_pct 8
  max_consecutive_losses 3 -> stop for the rest of the day
  max_trades_per_day 6
  reduce_at_fraction 0.5 -> once half of any loss limit is used, halve size
Losses are net of charges and counted by IST close date. Open trades count
their full planned risk against today's remaining budget.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import journal as J  # noqa: E402
from nse_core import plan as PL  # noqa: E402
from nse_core.timeutil import now_ist, parse_date  # noqa: E402

DEFAULTS = {"daily_loss_pct": 2.0, "weekly_loss_pct": 5.0, "monthly_loss_pct": 8.0,
            "max_consecutive_losses": 3, "max_trades_per_day": 6, "reduce_at_fraction": 0.5}


def evaluate(rows: list[dict], capital: float, today: date, rules: dict) -> dict:
    closed = sorted(J.closed(rows), key=lambda r: r["closed_at"])
    def pnl_between(start: date, end: date) -> float:
        return sum(float(r["net_pnl"]) for r in closed if start <= parse_date(r["closed_at"]) <= end)
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)
    windows = {
        "daily": (pnl_between(today, today), rules["daily_loss_pct"]),
        "weekly": (pnl_between(week_start, today), rules["weekly_loss_pct"]),
        "monthly": (pnl_between(month_start, today), rules["monthly_loss_pct"]),
    }
    today_closed = [r for r in closed if parse_date(r["closed_at"]) == today]
    opened_today = [r for r in rows if parse_date(r["opened_at"]) == today]
    open_risk = sum(J.fnum(r.get("risk_rs"), 0) for r in rows if r.get("status") == "open")
    streak = 0
    for r in reversed(today_closed):
        if float(r["net_pnl"]) <= 0:
            streak += 1
        else:
            break

    reasons, decision, size_factor = [], "ALLOW", 1.0
    detail = {}
    for name, (pnl, pct) in windows.items():
        limit = capital * pct / 100.0
        used = max(0.0, -pnl)
        detail[name] = {"net_pnl_rs": round(pnl, 2), "limit_rs": round(limit, 2),
                        "used_pct_of_limit": round(100 * used / limit, 1) if limit else 0,
                        "remaining_rs": round(max(0.0, limit - used), 2)}
        if used >= limit:
            decision = "HALT"
            reasons.append(f"{name} loss Rs {used:,.0f} reached the {pct}% limit (Rs {limit:,.0f})")
        elif used >= limit * rules["reduce_at_fraction"] and decision != "HALT":
            decision, size_factor = "REDUCE", 0.5
            reasons.append(f"{name} loss used {100 * used / limit:.0f}% of its limit: halve size")
    if streak >= rules["max_consecutive_losses"]:
        decision = "HALT"
        reasons.append(f"{streak} losses in a row today: stop for the day")
    if len(opened_today) >= rules["max_trades_per_day"]:
        decision = "HALT"
        reasons.append(f"{len(opened_today)} trades opened today (max {rules['max_trades_per_day']})")
    if decision == "HALT":
        size_factor = 0.0
    budget_today = max(0.0, min(d["remaining_rs"] for d in detail.values()) - open_risk)
    if decision != "HALT" and budget_today <= 0:
        decision, size_factor = "HALT", 0.0
        reasons.append("open positions' planned risk already uses the remaining loss budget")
    if not reasons:
        reasons.append("All limits clear")
    return {"date": today.isoformat(), "decision": decision, "size_factor": size_factor,
            "max_new_risk_today_rs": round(budget_today if decision != "HALT" else 0.0, 2),
            "losing_streak_today": streak, "trades_opened_today": len(opened_today),
            "open_positions_risk_rs": round(open_risk, 2), "windows": detail, "reasons": reasons,
            "rules": rules}


def check_plan(p: dict, d: dict) -> dict:
    """PASS / REDUCE / BLOCK for one plan against today's decision and remaining risk budget."""
    per_unit = PL.risk_per_unit(p)
    size = p.get("size") or {}
    qty = size.get("quantity") or p.get("qty")
    risk = size.get("risk_rs") if size.get("risk_rs") is not None else (per_unit * qty if qty else None)
    budget = d["max_new_risk_today_rs"]
    lot = int(size.get("lot_size") or p.get("lot_size") or 1)
    max_qty = int(budget // (per_unit * lot)) * lot if per_unit else None
    if d["decision"] == "HALT" or budget <= 0:
        res, why = "BLOCK", "the circuit breaker says HALT for today"
    elif risk is None:
        res = "REDUCE" if d["decision"] == "REDUCE" else "PASS"
        why = "plan not sized yet: run size.py plan (it applies the size factor)"
    elif risk > budget:
        res, why = "REDUCE", f"plan risk Rs {risk:,.0f} is above today's remaining Rs {budget:,.0f}: cut to {max_qty} units or fewer"
    elif d["decision"] == "REDUCE" and (size.get("size_factor") or 1) > d["size_factor"]:
        res, why = "REDUCE", f"size is not yet cut to x{d['size_factor']}: re-run size.py plan"
    else:
        res, why = "PASS", f"plan risk Rs {risk:,.0f} fits today's remaining Rs {budget:,.0f}"
    return {"result": res, "why": why, "decision": d["decision"], "size_factor": d["size_factor"],
            "plan_risk_rs": round(risk, 2) if risk is not None else None, "max_new_risk_today_rs": budget,
            "max_qty_within_budget": max_qty, "date": d["date"]}


def to_markdown(d: dict) -> str:
    L = [f"## Circuit breaker {d['date']}: **{d['decision']}** (size x{d['size_factor']})", ""]
    if d.get("plan_check"):
        pc = d["plan_check"]
        L += [f"**Plan {d.get('plan_id')}: {pc['result']}**: {pc['why']}.", ""]
    L += [f"- {r}" for r in d["reasons"]]
    L += ["", f"Max new risk today: Rs {d['max_new_risk_today_rs']:,.0f}. Open-position risk: Rs {d['open_positions_risk_rs']:,.0f}.",
          "", "| Window | Net P&L | Limit | Used | Remaining |", "|---|---|---|---|---|"]
    for k, w in d["windows"].items():
        L.append(f"| {k} | Rs {w['net_pnl_rs']:,.0f} | Rs {w['limit_rs']:,.0f} | {w['used_pct_of_limit']}% | Rs {w['remaining_rs']:,.0f} |")
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--capital", type=float, required=True)
    p.add_argument("--journal"); p.add_argument("--date"); p.add_argument("--rules")
    for k, v in DEFAULTS.items():
        p.add_argument("--" + k.replace("_", "-"), type=type(v))
    p.add_argument("--plan", nargs="?", const="", help="check a plan.json (default ~/.nse-trading/plan.json)")
    p.add_argument("--no-write", dest="write", action="store_false", help="don't save risk_check into the plan")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    rules = dict(DEFAULTS)
    if a.rules:
        rules.update(json.loads(Path(a.rules).read_text()))
    for k in DEFAULTS:
        v = getattr(a, k)
        if v is not None:
            rules[k] = v
    today = parse_date(a.date) if a.date else now_ist().date()
    d = evaluate(J.load(a.journal), a.capital, today, rules)
    if a.plan is not None:
        pl = PL.load(a.plan or None)
        d["plan_id"] = pl.get("id")
        d["plan_check"] = check_plan(pl, d)
        PL.add_section(pl, "risk_check", d["plan_check"], "nse-drawdown-circuit-breaker")
        if a.write:
            d["plan_written"] = str(PL.save(pl, a.plan or None))
    print(json.dumps(d, indent=2) if a.json else to_markdown(d))
    return d


if __name__ == "__main__":
    main()
