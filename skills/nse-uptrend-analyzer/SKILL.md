---
name: nse-uptrend-analyzer
description: Score the trend (0-100) and trend stage of Nifty 50, Bank Nifty, Fin Nifty, Midcap Select, Nifty 500 and the Nifty sector indices from daily candles, checking price against the 20, 50 and 200-day averages, average slopes, distance from the 52-week high, higher highs and lows, RSI and ATR. Use when the user asks whether Nifty or a sector is in an uptrend, which indices are strongest, or for the trend input to an exposure decision.
---

# NSE Uptrend Analyzer

## Run
```bash
python3 scripts/trend.py                                  # the five main indices
python3 scripts/trend.py --sectors                        # plus 16 sector indices (needs the instrument master)
python3 scripts/trend.py --indices "NIFTY 50,NIFTY IT,NIFTY METAL"
python3 scripts/trend.py --data-dir candles/ --no-dhan    # NIFTY_50.csv, NIFTY_BANK.csv ...
python3 scripts/trend.py --json > trend.json              # for nse-exposure-coach
```
Data: `--data-dir` CSVs, then the cache in `~/.nse-trading/cache/daily/`, then Dhan. Sector indices need their Dhan security ids, which come from the instrument master (`--scrip-master`, downloaded automatically when api.dhan.co and images.dhan.co are reachable). Pin any id in `~/.nse-trading/index_ids.json` as `{"NIFTY IT": 123}`.

## Scoring (100 points)
close > 20-DMA (10), > 50-DMA (15), > 200-DMA (20); 20 > 50-DMA (10); 50 > 200-DMA (15); 50-DMA rising over 10 sessions (10); 200-DMA rising over 20 sessions (10); within 5% of the 52-week high (5); higher high and higher low, last 20 vs prior 20 sessions (5).

| Score | Stage |
|---|---|
| 80+ | Strong uptrend |
| 60-79 | Uptrend |
| 40-59 | Transition |
| 20-39 | Downtrend |
| <20 | Strong downtrend |

The regime score in `--json` is Nifty 50's score (the headline), with the average across indices alongside.

## Output
Lead with Nifty's stage and score, then the table, then which checks Nifty fails. Point out divergences between indices (for example Nifty in an uptrend while Midcap Select or Bank Nifty is in transition). RSI above 75 or price more than 8% above the 50-DMA means extended: say that chasing is risky even in a strong uptrend. For option traders, ATR% gives a sense of the daily range.
