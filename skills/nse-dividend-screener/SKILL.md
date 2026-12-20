---
name: nse-dividend-screener
description: Screen NSE stocks for dividend yield, years of consecutive payouts, dividend-per-share growth and cuts, from NSE corporate-action files, with prices from candles, plus upcoming ex-dates and a dividend-payer-pullback filter. Use when the user asks for high-dividend or dividend-growth stocks in India, Nifty dividend yield, upcoming ex-dividend dates, or dividend stocks on a dip.
---

# NSE Dividend Screener

## Step 1: corporate actions file
NSE → Corporate filings → Corporate actions, filtered to Equity. Export as CSV for as many years as needed (5+ years for consistency and growth). The script reads SYMBOL, PURPOSE and EX-DATE and parses amounts like "Interim Dividend - Rs 5 Per Share". Special dividends are reported but kept out of the trailing yield unless `--include-special` is set.

## Step 2: run
```bash
python3 scripts/dividends.py --actions CF-CA-equities.csv --min-yield 2 --min-years 5
python3 scripts/dividends.py --actions ca.csv --universe nifty500 --min-yield 1.5 --max-cuts 1
python3 scripts/dividends.py --actions ca.csv --upcoming 30
python3 scripts/dividends.py --actions ca.csv --universe nifty50 --pullback
```
Prices come from `--data-dir`, the cache or Dhan.

## Metrics
- **Yield:** trailing 12-month regular dividends per share ÷ latest close.
- **Years paid:** completed financial years (April to March) with a regular dividend.
- **3-year DPS CAGR,** and **cuts:** years where the dividend fell more than 10%.
- **Pullback:** price above the 200-DMA but below the 50-DMA and within 10% of it. A dividend-growth stock on a dip in an uptrend.

## Output
Lead with the top yields that also have long records, then the table and upcoming ex-dates. Point out yields inflated by a falling price, or by a one-off year, and PSU names where dividends follow government needs. Tax: dividends are taxed at slab rates, with 10% TDS above Rs 10,000 per company per year. Buying just before the ex-date only for the dividend doesn't work, because the price drops by about the dividend and the dividend is taxed.
