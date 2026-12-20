---
name: nse-canslim-screener
description: Run William O'Neil's CAN SLIM screen on NSE stocks using quarterly EPS and sales the user supplies (Dhan has no fundamentals), plus price, volume, RS rating and market direction from candles, and optional FII/DII shareholding. Use when the user asks for CAN SLIM stocks, growth stocks with accelerating earnings, or to check a stock against CAN SLIM rules.
---

# NSE CAN SLIM Screener

## Step 1: fundamentals file (the user supplies it)
`results.csv`, one row per stock per quarter (8+ quarters for the A test):
```
symbol,period,eps,sales
DIXON,Q2FY27,48.2,14850
DIXON,2026-06-30,41.0,12900
```
`period` takes a quarter-end date, `Sep 2026`, or `Q2FY27` (Indian FY: Q1 = Apr-Jun). Use consolidated diluted EPS before exceptional items where available. Sources: company results on NSE (Corporate filings → Financial results), screener.in exports, or the user's data vendor. If the user gives numbers in chat or a screenshot, write the CSV for them first.

Optional `holdings.csv` (shareholding pattern): `symbol,period,fii,dii,promoter` in % for the I test.

## Step 2: run
```bash
python3 scripts/canslim.py --fundamentals results.csv
python3 scripts/canslim.py --fundamentals results.csv --holdings shp.csv --universe nifty500
python3 scripts/canslim.py --fundamentals results.csv --data-dir candles/ --no-dhan --json
```
By default the universe is the stocks in the file, and the RS rating is ranked among them. Pass `--universe nifty500` (or `nifty50`, `fno`, ...) for a fair RS rank.

## Letters
| | Test (default) |
|---|---|
| C | Latest quarter EPS +25% YoY and sales +20% YoY, or EPS growth accelerating three quarters running |
| A | Trailing-4-quarter EPS +25% YoY, and no fall the year before |
| N | Within 15% of the 52-week high (new products and management can't be checked from data; ask) |
| S | Up-day volume above down-day volume over 50 sessions |
| L | RS rating 80+ |
| I | FII + DII holding up versus last quarter |
| M | Nifty 500 above its 50-DMA, and the 50-DMA above the 200-DMA (or use nse-ftd-detector) |

## Output
Lead with stocks scoring 6+ of 7, then the table with ✓/✗/- per letter and the EPS numbers behind C and A. Call out stale results (older than about 5 months) and turnaround cases where the base quarter's EPS was zero or negative (growth isn't defined there; say so). When M fails, say that O'Neil's rule is not to buy new positions in a correction, however good the stock.
