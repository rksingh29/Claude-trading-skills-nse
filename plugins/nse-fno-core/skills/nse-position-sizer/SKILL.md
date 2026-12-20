---
name: nse-position-sizer
description: Size NSE trades in lots or shares from a rupee risk budget, after Indian charges (STT, exchange fees, GST, stamp duty, brokerage). Covers Nifty, Bank Nifty, FinNifty, Midcap Nifty and Sensex option buying, option selling with margin, index and stock futures, and cash equity, plus Kelly sizing. Use when the user asks how many lots or shares to trade, what to risk per trade, or whether a setup fits their capital.
---

# NSE Position Sizer

Turns a trade idea (entry, stop, capital, risk %) into a lot or share count. Lot sizes, the stop, the capital cap and round-trip charges are all applied, and every number is shown.

## When to use
- "How many Nifty lots can I buy at 120 with a stop at 85 on 5 lakh capital?"
- "Size a Bank Nifty futures long, entry 59200, stop 58900."
- "I want to sell a 60-rupee Nifty option with a stop at 120. How many lots fit my margin?"
- "How many RELIANCE shares for a 0.75% risk?"
- "What does Kelly say for a 42% win rate and 2.1R average winner?"

## Inputs to collect
Ask only for what's missing:
- **capital** in rupees, and **risk-pct** (default 1%).
- For options and futures: **underlying**, **entry**, **stop**. Stock F&O also needs **--lot-size**, taken from the Dhan instrument master or the NSE contract page.
- For option selling: **margin per lot**, from Dhan's margin calculator. This skill doesn't estimate SPAN margin.

## How to run
```bash
python3 scripts/size.py option-buy  --underlying NIFTY --entry 120 --stop 85 --target 190 --capital 500000 --risk-pct 1
python3 scripts/size.py option-sell --underlying NIFTY --premium 60 --stop-premium 120 --margin-per-lot 110000 --capital 1000000
python3 scripts/size.py future      --underlying BANKNIFTY --side long --entry 59200 --stop 58900 --capital 800000 --margin-per-lot 120000
python3 scripts/size.py equity      --symbol RELIANCE --entry 1480 --stop 1440 --capital 500000 --risk-pct 0.75
python3 scripts/size.py kelly       --win-rate 0.42 --avg-win 2.1 --avg-loss 1.0
```
Add `--json` for machine-readable output, `--brokerage N` for your rupees per order, and `--max-lots N` for a hard cap.

## How it decides
- **Risk per lot** = (entry - stop) x lot size + round-trip charges at the stop. Lots = floor(risk budget / risk per lot).
- **Option buying** is also capped by `--max-capital-pct` (default 10% of capital in premium). A gap can take premium to zero, so the report shows that worst case too.
- **Option selling** is capped by both risk and margin (`--max-margin-pct`, default 50%). Explain that a naked short can lose more than the stop on a gap, and suggest a hedge.
- **Futures** report notional and leverage, and the margin cap when a margin is given.
- If 0 lots fit, say so plainly and offer a tighter stop, a cheaper strike or skipping the trade. Never round up to 1 lot.

## Reference data (from `scripts/nse_core`)
- Lot sizes as of January 2026: NIFTY 65, BANKNIFTY 30, FINNIFTY 60, MIDCPNIFTY 120, SENSEX 20. NSE revises these. Override with `--lot-size`, `$NSE_LOT_SIZES='{"NIFTY":65}'` or `~/.nse-trading/lot_sizes.json`.
- Charges as of 1 April 2026: STT 0.15% on options sell premium and 0.05% on futures sell, stamp 0.003%/0.002% on the buy side, SEBI Rs 10 per crore, GST 18%, and brokerage of Rs 20 per order or 0.03%, whichever is lower. Override in `~/.nse-trading/charges.json`.

## Output
A table: recommended lots or shares, quantity, rupee risk at the stop, outlay or margin, the constraint that limited the size, and any warning. Present the recommended size first, then one line on what limited it.

This is a planning calculator, not advice. It never places orders.

## From a plan.json
`python3 scripts/size.py plan --capital 1000000 --risk-pct 0.5` sizes the latest `~/.nse-trading/plan.json` (from nse-orb-scanner or nse-breakout-planner; `--plan PATH` for another). It picks option-buy, option-sell (needs `--margin-per-lot`), future or equity from the plan, applies the circuit breaker's size factor if the plan has one (or `--size-factor`), and saves `size`, `qty` and `lots` back into the plan (`--no-write` to skip).
