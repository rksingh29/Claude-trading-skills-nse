---
name: nse-breakout-planner
description: Turn an NSE breakout setup into a trade plan - buy-stop entry above the pivot, stop, 2R and 3R targets, buy zone and chase limit, and share quantity from a rupee risk budget after delivery charges, capped by position size and liquidity - for one stock or every setup from nse-vcp-screener. Use when the user asks how to enter, where to put the stop, or how many shares to buy for an NSE breakout or swing trade.
---

# NSE Breakout Planner

## Run
```bash
python3 scripts/plan.py --symbol DIXON --pivot 18450 --stop 17600 --capital 1000000
python3 scripts/plan.py --symbol DIXON --capital 1000000                # pivot = 20-session high, stop from structure/ATR
python3 scripts/plan.py --from-vcp vcp.json --capital 1000000 --size-factor 0.75
python3 scripts/plan.py --symbol TCS --pivot 4200 --stop 4050 --capital 500000 --risk-pct 0.5 --json
```
`--size-factor` comes from nse-exposure-coach. Candles (for ATR, the current price and liquidity) come from `--data-dir`, the cache or Dhan; with `--pivot` and `--stop` given, the plan works without candles.

## Rules
- **Entry:** buy-stop at pivot + 0.1%, rounded to the Rs 0.05 tick. **Buy zone:** up to 5% above the pivot. Beyond that the plan says SKIP (extended).
- **Stop:** given, or the lower of the 10-session low and entry − 2 × ATR(14), never more than 8% below entry.
- **Shares:** risk budget (capital × risk % × size factor) ÷ (entry − stop + delivery charges per share), capped at 25% of capital per position and 2% of the 20-day average traded value.
- **Targets:** 2R and 3R. Manage: sell a third at 2R and move the stop to breakeven, trail the rest under the 10 or 21-day EMA, and exit if the breakout closes back under the pivot within 3 sessions.
- For F&O stocks (with the instrument master), it also shows how many futures lots fit the same rupee risk. A futures lot often carries far more risk than the budget allows, so say so when it shows 0 lots.

## Output
Per stock: the action (WAIT with the buy-stop, IN BUY ZONE, or SKIP), entry, stop, targets, shares, and the binding limit. Then total risk if every plan triggers. If it exceeds about 5-6% of capital, suggest taking only the best two or three. The skill never places orders: the user enters the buy-stop and stop-loss (or a Dhan forever/GTT order) themselves. Record taken trades with nse-trade-journal.

## Handing off a plan
Add `--write-plan SYMBOL` to save one breakout as `~/.nse-trading/plan.json` (delivery equity, long, entry, stop, 2R target, the share count as its size). Then `check.py --plan` (circuit breaker), `journal.py add --plan` and `check_exits.py --plan` can pick it up.
