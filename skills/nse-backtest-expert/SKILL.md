---
name: nse-backtest-expert
description: Review NSE F&O and equity backtest results or live journal trades for a real edge. Re-costs every trade with Indian charges and slippage, then reports profit factor, expectancy, drawdown, Sharpe, streaks, results by weekday, entry hour and expiry day, a 2x/3x slippage stress test and a bootstrap drawdown, and flags NSE rule changes (STT hikes, the expiry-day move, lot-size changes) inside the test period. Use when the user shares backtest trades, asks whether a strategy works, or wants to stress-test their trading.
---

# NSE Backtest Expert

Judges a trade list: does the edge survive realistic Indian costs and execution?

## Inputs
- A trade CSV from any backtester (AlgoTest, Stockmock, OpenAlgo, Python, Amibroker export) with `entry_time, exit_time, side, entry, exit, qty` (or `lots`), plus an optional `instrument`, or
- the user's own closed trades from nse-trade-journal, via `--journal`.

If the user's file uses different column names, rename them in a quick pre-step and say what you mapped. Don't guess the side or quantity.

## Run
```bash
python3 scripts/evaluate.py --trades trades.csv --underlying NIFTY --capital 500000
python3 scripts/evaluate.py --trades trades.csv --instrument future --slippage 1.5
python3 scripts/evaluate.py --journal --capital 500000 --json
```
Default slippage is 0.5 points per side for options and 1 point for futures. Ask the user how they fill (market or limit orders, time of day) and adjust.

## How to present
1. **Verdict first**, in 2-4 lines: is there an edge after costs, how big is it, and how fragile.
2. The key table: gross vs net (cost drag), win rate, payoff, PF, expectancy, max drawdown and the bootstrap 95th-percentile drawdown, net P&L at 2x and 3x slippage.
3. Where the money comes from: by weekday and expiry day vs other days. Point out concentration.
4. NSE regime breaks inside the period. Recommend re-running each side of a break separately.
5. One or two concrete next tests, from `references/nse_backtest_pitfalls.md`.

Be direct about weak results, such as fewer than 30 trades, PF under 1.2 after costs, or an edge that disappears at 2x slippage. Don't call a strategy profitable from a small sample.

## References
- `references/nse_backtest_pitfalls.md`: NSE structural breaks, costs, data traps (look-ahead, expired contracts, F&O list survivorship) and robustness checks.
