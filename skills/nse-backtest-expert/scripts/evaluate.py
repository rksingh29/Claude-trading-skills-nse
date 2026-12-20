#!/usr/bin/env python3
"""Stress-test a list of NSE trades (backtest output or the live journal).

  evaluate.py --trades trades.csv [--underlying NIFTY] [--slippage 0.5] [--capital 500000]
  evaluate.py --journal                                   # use nse-trade-journal closed trades

trades.csv columns (case-insensitive; extra columns ignored):
  entry_time, exit_time, side (long/short), entry, exit, qty (or lots), instrument
  (option/future/equity/equity_intraday, default option)
Prices are per unit. Net P&L deducts Indian charges and slippage (points per
side, default 0.5 for options, 1 for index futures).

Reports: net vs gross, cost drag, win rate, payoff, profit factor, expectancy,
max drawdown, Sharpe (daily), streaks, breakdowns by weekday / entry hour /
expiry day, slippage stress (x2, x3), bootstrap drawdown distribution,
regime-break warnings and a verdict.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import charges as ch  # noqa: E402
from nse_core import contracts, io, journal as J  # noqa: E402
from nse_core.timeutil import to_ist  # noqa: E402

# Structural changes that can make older NSE F&O results unrepresentative.
REGIME_BREAKS = [
    (date(2024, 10, 1), "STT on options raised to 0.1% of premium"),
    (date(2024, 11, 20), "Weekly expiries limited to one index per exchange (Bank Nifty, FinNifty, Midcap weeklies ended)"),
    (date(2025, 9, 1), "Nifty weekly expiry moved from Thursday to Tuesday"),
    (date(2025, 12, 31), "Nifty lot 75->65, Bank Nifty 35->30"),
    (date(2026, 4, 1), "STT raised: options 0.15% of premium, futures 0.05%"),
]


def load_trades(a) -> list[dict]:
    raw = J.closed(J.load(a.journal_path)) if a.journal else io.read_csv(a.trades)
    out = []
    for r in raw:
        r = {k.lower().strip(): v for k, v in r.items()}
        et = r.get("entry_time") or r.get("opened_at") or r.get("date")
        xt = r.get("exit_time") or r.get("closed_at") or et
        qty = J.fnum(r.get("qty"))
        if not qty and r.get("lots"):
            qty = float(r["lots"]) * contracts.spec(a.underlying).lot_size
        out.append({"entry_time": to_ist(et), "exit_time": to_ist(xt),
                    "side": (r.get("side") or "long").lower(), "entry": float(r["entry"]),
                    "exit": float(r["exit"]), "qty": int(qty or 0),
                    "instrument": (r.get("instrument") or a.instrument).lower()})
    out.sort(key=lambda t: t["entry_time"])
    if not out:
        raise SystemExit("no trades found")
    return out


def net_pnls(trades, slip, rates) -> list[float]:
    res = []
    for t in trades:
        sgn = 1 if t["side"] == "long" else -1
        gross = sgn * (t["exit"] - t["entry"]) * t["qty"]
        cost = ch.round_trip(t["instrument"], t["entry"], t["exit"], t["qty"], t["side"], rates)["total"]
        res.append(gross - cost - 2 * slip * t["qty"])
    return res


def metrics(pnl: list[float], trades, capital) -> dict:
    wins = [x for x in pnl if x > 0]
    losses = [x for x in pnl if x <= 0]
    eq = peak = 0.0
    mdd = 0.0
    for x in pnl:
        eq += x; peak = max(peak, eq); mdd = min(mdd, eq - peak)
    daily = defaultdict(float)
    for x, t in zip(pnl, trades):
        daily[t["exit_time"].date()] += x
    dv = list(daily.values())
    sharpe = (statistics.mean(dv) / statistics.stdev(dv) * math.sqrt(250)) if len(dv) > 2 and statistics.stdev(dv) else None
    streak = worst = 0
    for x in pnl:
        streak = streak + 1 if x <= 0 else 0
        worst = max(worst, streak)
    return {
        "trades": len(pnl), "net_pnl_rs": round(sum(pnl), 2),
        "win_rate_pct": round(100 * len(wins) / len(pnl), 1),
        "avg_win_rs": round(statistics.mean(wins), 2) if wins else 0.0,
        "avg_loss_rs": round(statistics.mean(losses), 2) if losses else 0.0,
        "payoff_ratio": round(statistics.mean(wins) / -statistics.mean(losses), 2) if wins and losses and statistics.mean(losses) < 0 else None,
        "profit_factor": round(sum(wins) / -sum(losses), 2) if losses and sum(losses) < 0 else None,
        "expectancy_rs": round(sum(pnl) / len(pnl), 2),
        "max_drawdown_rs": round(mdd, 2),
        "max_drawdown_pct_of_capital": round(100 * mdd / capital, 2) if capital else None,
        "return_pct_of_capital": round(100 * sum(pnl) / capital, 2) if capital else None,
        "sharpe_daily_annualised": round(sharpe, 2) if sharpe is not None else None,
        "trading_days": len(dv), "longest_losing_streak": worst,
    }


def breakdown(pnl, trades, keyfn) -> dict:
    g = defaultdict(list)
    for x, t in zip(pnl, trades):
        g[keyfn(t)].append(x)
    return {str(k): {"trades": len(v), "net_rs": round(sum(v), 2),
                     "win_rate_pct": round(100 * sum(1 for x in v if x > 0) / len(v), 1)}
            for k, v in sorted(g.items())}


def bootstrap_dd(pnl, n=2000, seed=7) -> dict:
    rnd = random.Random(seed)
    dds = []
    for _ in range(n):
        eq = peak = dd = 0.0
        for x in (rnd.choice(pnl) for _ in pnl):
            eq += x; peak = max(peak, eq); dd = min(dd, eq - peak)
        dds.append(dd)
    dds.sort()
    return {"median_dd_rs": round(dds[n // 2], 2), "p95_dd_rs": round(dds[int(n * 0.05)], 2),
            "p99_dd_rs": round(dds[int(n * 0.01)], 2)}


def verdict(base, s2, s3, n, breaks_crossed) -> list[str]:
    v = []
    if n < 30:
        v.append(f"Only {n} trades: too few to trust any edge. Aim for 100 or more, across different market conditions.")
    elif n < 100:
        v.append(f"{n} trades: an early read. Treat the stats as provisional.")
    pf = base["profit_factor"]
    if pf is None or pf < 1.0:
        v.append("Loses money after charges and slippage.")
    elif pf < 1.2:
        v.append(f"Profit factor {pf} after costs is thin; a little extra slippage can erase it.")
    else:
        v.append(f"Profit factor {pf} after costs.")
    if s2["net_pnl_rs"] <= 0 < base["net_pnl_rs"]:
        v.append("The edge disappears at 2x slippage: execution quality decides this strategy.")
    elif s3["net_pnl_rs"] > 0:
        v.append("Still profitable at 3x slippage: robust to execution costs.")
    for d, what in breaks_crossed:
        v.append(f"Data spans {d.isoformat()} ({what}). Compare results before and after.")
    return v


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--trades"); src.add_argument("--journal", action="store_true")
    p.add_argument("--journal-path"); p.add_argument("--underlying", default="NIFTY")
    p.add_argument("--instrument", default="option")
    p.add_argument("--slippage", type=float, help="points per side (default 0.5 options, 1 futures)")
    p.add_argument("--capital", type=float, default=0.0); p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)

    trades = load_trades(a)
    rates = ch.load_rates()
    slip = a.slippage if a.slippage is not None else (1.0 if a.instrument == "future" else 0.5)
    gross = [(1 if t["side"] == "long" else -1) * (t["exit"] - t["entry"]) * t["qty"] for t in trades]
    base_pnl = net_pnls(trades, slip, rates)
    base = metrics(base_pnl, trades, a.capital)
    s2 = metrics(net_pnls(trades, 2 * slip, rates), trades, a.capital)
    s3 = metrics(net_pnls(trades, 3 * slip, rates), trades, a.capital)
    try:
        sp = contracts.spec(a.underlying)
        exp_wd = sp.expiry_weekday
    except KeyError:
        exp_wd = 1
    first, last = trades[0]["entry_time"].date(), trades[-1]["exit_time"].date()
    crossed = [(d, w) for d, w in REGIME_BREAKS if first < d <= last]
    out = {
        "period": [first.isoformat(), last.isoformat()], "slippage_points_per_side": slip,
        "gross_pnl_rs": round(sum(gross), 2), "cost_drag_rs": round(sum(gross) - sum(base_pnl), 2),
        "cost_drag_pct_of_gross": round(100 * (sum(gross) - sum(base_pnl)) / abs(sum(gross)), 1) if sum(gross) else None,
        "base": base,
        "stress": {"slippage_x2": {k: s2[k] for k in ("net_pnl_rs", "profit_factor", "max_drawdown_rs")},
                   "slippage_x3": {k: s3[k] for k in ("net_pnl_rs", "profit_factor", "max_drawdown_rs")}},
        "bootstrap_drawdown": bootstrap_dd(base_pnl),
        "by_weekday": breakdown(base_pnl, trades, lambda t: t["entry_time"].strftime("%u-%a")),
        "by_entry_hour": breakdown(base_pnl, trades, lambda t: f"{t['entry_time'].hour:02d}:00"),
        "expiry_weekday_vs_other": breakdown(base_pnl, trades,
                                             lambda t: "expiry weekday" if t["entry_time"].weekday() == exp_wd else "other days"),
        "regime_breaks_in_period": [f"{d}: {w}" for d, w in crossed],
    }
    out["verdict"] = verdict(base, s2, s3, len(trades), crossed)
    if a.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        b = base
        print(f"## Backtest review {out['period'][0]} to {out['period'][1]} ({b['trades']} trades)\n")
        print("**Verdict**"); [print(f"- {x}") for x in out["verdict"]]
        print(f"\n| Metric | Value |\n|---|---|\n| Gross P&L | Rs {out['gross_pnl_rs']:,.0f} |"
              f"\n| Charges + slippage | Rs {out['cost_drag_rs']:,.0f} ({out['cost_drag_pct_of_gross']}% of gross) |"
              f"\n| Net P&L | Rs {b['net_pnl_rs']:,.0f} |\n| Win rate | {b['win_rate_pct']}% |"
              f"\n| Payoff ratio | {b['payoff_ratio']} |\n| Profit factor | {b['profit_factor']} |"
              f"\n| Expectancy / trade | Rs {b['expectancy_rs']:,.0f} |\n| Max drawdown | Rs {b['max_drawdown_rs']:,.0f} |"
              f"\n| Bootstrap 95th-pct drawdown | Rs {out['bootstrap_drawdown']['p95_dd_rs']:,.0f} |"
              f"\n| Sharpe (daily, annualised) | {b['sharpe_daily_annualised']} |"
              f"\n| Longest losing streak | {b['longest_losing_streak']} |"
              f"\n| Net at 2x / 3x slippage | Rs {s2['net_pnl_rs']:,.0f} / Rs {s3['net_pnl_rs']:,.0f} |")
        print("\n| Weekday | Trades | Net Rs | Win % |\n|---|---|---|---|")
        for k, v in out["by_weekday"].items():
            print(f"| {k[2:]} | {v['trades']} | {v['net_rs']:,.0f} | {v['win_rate_pct']} |")
    return out


if __name__ == "__main__":
    main()
