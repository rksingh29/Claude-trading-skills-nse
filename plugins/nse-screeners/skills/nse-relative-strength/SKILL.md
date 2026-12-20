---
name: nse-relative-strength
description: Rank NSE stocks (Nifty 50, Nifty 100, Nifty 200, Nifty 500, the F&O list or any list) by an IBD-style 1-99 relative strength rating against Nifty 500, with 1, 3, 6 and 12-month relative returns, RS-line new highs, distance from the 52-week high, liquidity and the strongest industries. Use when the user asks for the strongest stocks, RS leaders, outperformers versus Nifty, or a watchlist for swing trades.
---

# NSE Relative Strength

## Run
```bash
python3 scripts/rank.py                               # Nifty 50 + Nifty 500 (default), Nifty 50 members tagged N50
python3 scripts/rank.py --universe nifty50
python3 scripts/rank.py --universe fno --top 40 --min-turnover 25
python3 scripts/rank.py --symbols RELIANCE,TCS,HDFCBANK
python3 scripts/rank.py --universe my_list.csv --data-dir candles/ --no-dhan --json > rs.json
```
**Universes:** `nifty50`, `nifty100`, `nifty200`, `nifty500`, `niftynext50`, `midcap150`, `smallcap250` (constituent files from niftyindices.com, cached in `~/.nse-trading/universes/` and refreshed monthly; if the download is blocked, the error says where to save the file), `fno` (F&O stocks from the Dhan instrument master), or any CSV with a `Symbol` column or one symbol per line. Comma-separate to combine, e.g. `nifty50,midcap150`.

Candles come from `--data-dir`, then the cache in `~/.nse-trading/cache/daily/`, then Dhan. A first Nifty 500 run makes about 500 Dhan calls and takes a few minutes; later runs only fetch new days.

## Method
- **RS rating 1-99:** percentile rank of 0.4 × 3-month + 0.2 × 6-month + 0.2 × 9-month + 0.2 × 12-month return across the chosen universe. It is relative to that universe: an RS of 90 within Nifty 50 means the top 10% of 50 stocks.
- **Relative returns:** stock return minus Nifty 500 return, in percentage points.
- **RS line new high:** stock/benchmark ratio at its 52-week high. When this happens before price makes a new high, it's a classic leadership tell.
- **Industries:** average RS by the Industry column of NSE's constituents file (3+ stocks).

## Output
Lead with the top names and the strongest industries, then the table. Flag illiquid names (low turnover) and stocks far below their 52-week high despite high RS (strong only because they bounced). Feed leaders to nse-vcp-screener or nse-breakout-planner.
