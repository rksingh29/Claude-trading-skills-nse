---
name: nse-orb-scanner
description: Opening-range breakout (ORB) scanner and entry timer for Nifty and Bank Nifty futures and NSE F&O stocks, from Dhan 1- or 5-minute candles. Reports which symbols are forming, armed, triggered or expired, with volume and VWAP confirmation, range-vs-ATR filters, entry, stop and 2R target, and can save the setup as plan.json for the time machine, sizer, circuit breaker, journal and exit manager. Use when the user asks for an ORB scan, opening range levels, "has Nifty broken its 15-minute range", or an intraday entry plan. Never places orders.
---

# NSE ORB Scanner

Finds opening-range breakouts on NSE intraday bars and tells you, bar by bar, whether each setup is still forming, armed, triggered or dead. Analysis only: it never places an order.

## When to use
- "Scan Nifty and Bank Nifty futures for an ORB this morning."
- "Which of RELIANCE, SBIN, TCS, INFY have broken their 30-minute range?"
- "What are today's opening-range levels on Bank Nifty, and is the range too wide to trade?"
- "Save the Nifty ORB as a plan." (then the time machine, sizer and journal can pick it up)

## How to run
```bash
python3 scripts/orb.py --symbols NIFTY,BANKNIFTY                     # front-month index futures, live from Dhan
python3 scripts/orb.py --symbols RELIANCE,SBIN,TCS --or-minutes 30   # cash market (add --stock-futures for FUTSTK)
python3 scripts/orb.py --symbols NIFTY --confirm retest --volx 2
python3 scripts/orb.py --symbols NIFTY --write-plan NIFTY            # save the setup to ~/.nse-trading/plan.json
python3 scripts/orb.py --csv-dir bars/ --symbols NIFTY --date 2026-12-18   # offline: bars/NIFTY.csv
```
Add `--json` for machine-readable output. Dhan needs `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN` (or `~/.nse-trading/dhan.env`). Bars for the past ~15 sessions are fetched too, to measure the daily ATR.

## Rules (every one is a flag)
| Rule | Default |
|---|---|
| Opening range | first `--or-minutes` 15 after 09:15 |
| Trigger | first `--interval` 5-minute bar closing beyond the range, by `--cutoff` 11:30 |
| Confirmation | breakout bar volume ≥ `--volx` 1.5 × average range bar, close on the right side of VWAP; `--confirm retest` waits for a pullback to the edge |
| Filter | skip if range > `--max-or-atr` 0.6 × daily ATR; flag a range < 0.25 ATR |
| Plan | entry = trigger close (or edge + `--buffer-pct` 0.05% while armed); stop = other side (`--stop mid` for the middle); target = `--target-r` 2 × risk; square-off 15:15 |

States: FORMING, ARMED, TRIGGERED (with result so far and R now), EXPIRED, SKIP, NO DATA, ERROR.

## The plan.json handoff
`--write-plan SYMBOL` saves one setup (use `--side` to pick long or short while it is only armed). Next steps, all optional:
1. `nse-intraday-time-machine`: odds of target first, stop first or square-off.
2. `nse-position-sizer`: `size.py plan --capital ...` adds lots or shares.
3. `nse-drawdown-circuit-breaker`: `check.py --plan` checks today's risk budget.
4. `nse-trade-journal`: `journal.py add --plan` logs it.
5. `nse-exit-manager`: `check_exits.py --plan` manages it.

## Notes
- Index futures are used for Nifty and Bank Nifty because Dhan index candles carry no volume.
- Not tested live yet: Dhan intraday responses and futures resolution need a first run on your machine.
- The output is analysis, not advice. Intraday F&O loses most retail traders money; size small.
