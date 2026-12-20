---
name: nse-trade-journal
description: Keep an NSE trading journal of options, futures and equity trades, each with its setup and thesis, then review net P&L after Indian charges, R-multiples, win rate, expectancy, drawdown, and breakdowns by setup, weekday, underlying or month, plus postmortems on single trades. Use when the user wants to log, close or review a trade, check journal stats, or run a postmortem.
---

# NSE Trade Journal

A single CSV journal (default `~/.nse-trading/journal.csv`; override with `--journal` or `$NSE_JOURNAL`). nse-drawdown-circuit-breaker and nse-backtest-expert read the same file.

## When to use
- "Log this trade: bought 2 lots Nifty 26000 CE at 120, SL 85, target 190, ORB setup."
- "Close trade 20261220-ab12cd at 168, it hit target."
- "How am I doing this month?" / "Which setup makes money?" / "Postmortem on my last trade."

## Commands
```bash
python3 scripts/journal.py add --underlying NIFTY --instrument option --contract "NIFTY 22DEC26 26000 CE" \
  --side long --lots 2 --entry 120 --stop 85 --target 190 --setup orb-breakout --thesis "ORB above 26050"
python3 scripts/journal.py close --id <id> --exit 168 --reason target --mae 104 --mfe 175
python3 scripts/journal.py list --status open
python3 scripts/journal.py stats --since 2026-12-01 --by setup        # or underlying | weekday | month | exit_reason
python3 scripts/journal.py postmortem --id <id>
```
- `--lots` uses the index lot size (NIFTY 65, BANKNIFTY 30, ...). For stock F&O, add `--lot-size`.
- `instrument` is one of option, future, equity (delivery) or equity_intraday. It decides which charges apply on close.
- Times are IST. Use `--at "2026-12-18T10:05"` to backfill.

## How to work with the user
- Before adding a trade, confirm the contract, side, quantity, entry and stop. Ask for a stop if none was given, because R-multiples and the circuit breaker depend on it.
- When closing, ask for MAE and MFE (the worst and best price while the trade was open) if the user has them. The postmortem uses them to show how much of the move was captured.
- When the user shares a Dhan trade book or tradebook export, add each trade with `add` and close it with `close`, then summarise. Don't add trades the user hasn't confirmed.
- Answer stats questions in prose first ("Net Rs 18,450 over 23 trades, 43% winners, PF 1.6"), then the table. Name the weakest setup or weekday and how much it cost.

## Fields
`id, status, opened_at, closed_at, underlying, instrument, contract, side, qty, entry, stop, target, exit, exit_reason, setup, thesis, gross_pnl, charges, net_pnl, risk_rs, r_multiple, mae, mfe, tags, notes`

Charges use the April 2026 rates in `scripts/nse_core/charges.py`. Override them in `~/.nse-trading/charges.json`, for example `{"brokerage_per_order": 0}`.

## From a plan.json
`python3 scripts/journal.py add --plan` logs the latest `~/.nse-trading/plan.json` (or `--plan PATH`): underlying, instrument, contract, side, quantity from the sizer, entry, stop, target and setup come from the plan, and the time machine's odds go in the notes. Any flag given overrides the plan. The new journal id is saved back into the plan, and the plan becomes `open`. A plan can be journalled once.
