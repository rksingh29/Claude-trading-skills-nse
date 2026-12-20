---
name: nse-momentum-burst
description: Scan NSE stocks (F&O list by default, or Nifty 50, Nifty 500 or any list) for today's momentum bursts (4%+ up days on rising volume, closing strong), gap-ups that hold above the prior high on heavy volume (episodic pivots), and range-expansion breakouts, with liquidity and price-band flags. Use when the user asks for today's breakout stocks, 4% movers, gap-up stocks, momentum or Stockbee-style scans on NSE.
---

# NSE Momentum Burst

## Run (after 15:30 IST, or `--as-of` for a past day)
```bash
python3 scripts/burst.py                             # NSE F&O stocks (needs the instrument master)
python3 scripts/burst.py --universe nifty50,nifty500
python3 scripts/burst.py --min-gain 5 --min-turnover 20
python3 scripts/burst.py --data-dir candles/ --no-dhan --json
```
Universes and data sources are as in nse-relative-strength. Run after the close; a mid-session run uses a partial day only if the data source has it.

## Screens
| Screen | Rule |
|---|---|
| burst | close up 4%+ on volume above the prior day, close in the top third of the range, prior 3 sessions up no more than 10% |
| gap | open 3%+ above the prior high, close still above the prior high, volume 2.5x+ the 50-day average (episodic pivot) |
| range | widest range of the last 10 sessions with the close in the top quarter |
Liquidity floor: 20-day average traded value Rs 5 crore (`--min-turnover`). ⚠band flags closes at or near a 5%, 10% or 20% price band: stocks without F&O have circuit limits, and the queue at the limit is thin.

## Output
Lead with the counts and the strongest names, then the table, then industry clusters (several stocks in one industry bursting together is a theme). Bursts are short trades of 3-5 days: entry above the burst day's high, stop under its low. Gaps need a catalyst check (results, order wins, policy news). For sizing, use nse-breakout-planner with `--pivot` at the burst day's high and `--stop` at its low.
