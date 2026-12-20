---
name: nse-pair-trade-screener
description: Find statistically related NSE stock pairs (for example HDFCBANK/ICICIBANK, TCS/INFY) with hedge ratios, cointegration (ADF) tests, half-life and spread z-scores, and monitor a chosen pair for entry, exit and stop signals with lot-matched futures hedges. Use when the user asks about pair trading, spread or statistical arbitrage trades, relative-value trades, or whether two stocks have diverged.
---

# NSE Pair Trade Screener

## Run
```bash
python3 scripts/pairs.py --symbols HDFCBANK,ICICIBANK,KOTAKBANK,AXISBANK,SBIN
python3 scripts/pairs.py --universe nifty50 --same-industry --min-corr 0.8
python3 scripts/pairs.py --pair HDFCBANK:ICICIBANK --lots --scrip-master ~/.nse-trading/api-scrip-master.csv
```
`--same-industry` needs a universe CSV with an Industry column (the named NSE universes have one). Candles come from `--data-dir`, the cache or Dhan.

## Method
- **Hedge ratio:** OLS of log(A) on log(B) over `--lookback` sessions (default 250). The spread is log(A) − b·log(B).
- **Cointegration:** ADF t-statistic on the spread. A value below −3.34 means cointegrated at roughly 5% (Engle-Granger, two series). The screen keeps only cointegrated pairs; `--pair` reports any pair.
- **Half-life:** from an AR(1) fit. Pairs with a half-life of 5-30 sessions are the tradeable ones.
- **Signals:** enter at |z| ≥ 2 (short the rich leg, long the cheap one), exit at |z| ≤ 0.5, stop at |z| ≥ 3.5.
- **Lot matching:** `--lots` finds the futures lot combination closest to the hedge ratio and shows the mismatch.

## Output
Lead with live entry signals, then the table. Remind the user of three Indian constraints:
- **Short legs:** they must be futures (or stock lending and borrowing). Cash shorts must be closed the same day.
- **Lot sizes:** large stock F&O lots make small accounts hard to hedge.
- **Event risk:** results, mergers (HDFC and HDFC Bank, 2023) and regulatory action break relationships.

Test many pairs and some will look cointegrated by chance, so prefer pairs with an economic link (same industry, similar business). Re-test monthly.
