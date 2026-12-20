---
name: nse-market-breadth
description: Measure NSE market breadth (advances and declines, % of stocks above their 20, 50 and 200-day averages, 52-week highs and lows, breadth thrust and index-versus-breadth divergence) across the Nifty 500, the F&O stock list or any stock list, from Dhan daily candles or CSVs. Use when the user asks how broad the rally or sell-off is, whether the market is healthy under the surface, or for a breadth read before sizing up or down.
---

# NSE Market Breadth

Dhan has no breadth endpoint, so the script pulls one daily series per stock and computes breadth itself. Candles are cached in `~/.nse-trading/cache/daily/`, so the first Nifty 500 run takes a few minutes and later runs only fetch new days.

## Step 1: pick the universe
- **Nifty 500 (preferred):** the user downloads `ind_nifty500list.csv` from niftyindices.com (Indices → Equity → Broad Based → Nifty 500 → Index constituents). Any CSV with a `Symbol` column works, as does one symbol per line.
- **F&O stocks:** `--universe fno` builds the list (about 200 liquid stocks) from the Dhan instrument master. Say that this is a large-cap-heavy proxy and not the whole market.

## Step 2: run
```bash
python3 scripts/breadth.py --universe ind_nifty500list.csv
python3 scripts/breadth.py --universe fno --scrip-master ~/.nse-trading/api-scrip-master.csv
python3 scripts/breadth.py --universe nifty500.csv --data-dir candles/ --no-dhan   # user CSVs only
python3 scripts/breadth.py --universe nifty500.csv --json > breadth.json              # for nse-exposure-coach
```
Data comes from, in order: `--data-dir` CSVs (`<SYMBOL>.csv` with date, open, high, low, close, volume), the cache, then Dhan (`DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN`). `--as-of` reruns a past date.

## Reading it
| Score | Label | Typical meaning |
|---|---|---|
| 70+ | Strong | Most stocks above rising averages, new highs dominate |
| 55-70 | Healthy | Broad participation, normal pullbacks |
| 40-55 | Mixed | Narrow market; stock-specific, smaller size |
| 25-40 | Weak | Most stocks below their 50-DMA; defensive |
| <25 | Washed out | Capitulation zone; watch for a thrust or a follow-through day |

The score weights % above 200-DMA (30), % above 50-DMA (25), % above 20-DMA (15), the 10-day new-high share (15) and the 10-day advancing share (15).

- **Breadth thrust:** the 10-day EMA of the advancing share rose from below 40% to above 61.5% within 10 sessions. It is rare and has historically marked new up-legs.
- **Divergence:** the index is near its 20-day high while % above 50-DMA fell more than 5 points in 10 sessions (a narrowing rally), or the mirror image at lows.

Lead with the label, the score and one line on the trend of % above 50-DMA, then the table. Mention the stock count and any missing symbols. Breadth describes conditions; it is not a timing signal on its own. Pair it with nse-uptrend-analyzer and nse-ftd-detector, and feed the `--json` output to nse-exposure-coach.
