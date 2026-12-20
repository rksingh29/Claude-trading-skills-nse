---
name: nse-technical-analyst
description: Technical analysis of Nifty, Bank Nifty or NSE stock charts - from chart screenshots the user shares, or from daily candles - with key levels Indian traders use (CPR and its width, floor pivots, Camarilla, previous day/week/month high-low-close, swing support and resistance zones, moving averages, ATR range). Use when the user shares a chart, asks for support and resistance, CPR, pivot levels, or a technical view for tomorrow.
---

# NSE Technical Analyst

## From a chart screenshot
Read the chart before saying anything about it: the symbol, the timeframe, the date range and the indicators shown. If any of these isn't visible, say so instead of guessing. Then cover:
1. **Trend:** the sequence of highs and lows, and price against any visible moving averages.
2. **Structure:** the range, base, flag, wedge or breakout, with the price levels where it starts and ends.
3. **Levels:** support and resistance as zones (not single ticks), with the number of touches.
4. **Volume:** whether volume confirms the move (rising on breakouts, falling in pullbacks). Index charts have no volume of their own.
5. **Scenarios:** the bull case and the bear case, each with a trigger level and an invalidation level.
Never state certainty, and never give a target without the level that would prove it wrong.

## From candles (levels for the next session)
```bash
python3 scripts/levels.py --symbol NIFTY
python3 scripts/levels.py --symbol BANKNIFTY --as-of 2026-12-18
python3 scripts/levels.py --symbol RELIANCE --data-dir candles/ --no-dhan --json
```
Candles come from `--data-dir`, the cache or Dhan.

- **CPR (central pivot range):** pivot = (H+L+C)/3, BC = (H+L)/2, TC = 2 × pivot − BC.
  - A narrow CPR (20th percentile of 60 days or below) often comes before a trending day; a wide one before a range day.
  - CPR above the previous day's is a higher-value (bullish) relationship.
- **Floor pivots** R1-R3 and S1-S3, and **Camarilla** H3/H4/L3/L4: H3/L3 are common reversal levels and H4/L4 breakout levels.
- **Context:** the previous week's and month's high, low and close, swing zones from 120 sessions, the 20, 50 and 200-DMA, and the ATR(14) range.

## Output
Lead with the bias and the two or three levels that matter most, then the full table. For option traders, tie levels to strikes: for example, CPR at 25,980-26,010 means the 26,000 strike is the battleground, and nse-options-strategy-advisor's OI walls can confirm it. Levels are reference points, not signals.
