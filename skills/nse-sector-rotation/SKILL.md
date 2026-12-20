---
name: nse-sector-rotation
description: Rank Nifty sector indices (Bank, IT, Auto, Pharma, FMCG, Metal, Realty, PSU Bank, Energy and more) by relative strength against Nifty 50 or Nifty 500 over 1 week to 6 months, place each in an RRG-style quadrant (leading, weakening, lagging, improving) with a 4-week trail, and read whether cyclicals or defensives lead. Use when the user asks which sectors are leading or rotating in, where to look for stocks, or whether the market tone is risk-on.
---

# NSE Sector Rotation

## Run
```bash
python3 scripts/sectors.py                               # 9 core sectors vs Nifty 50
python3 scripts/sectors.py --all --benchmark "NIFTY 500" # 16 sectors
python3 scripts/sectors.py --sectors "NIFTY IT,NIFTY PHARMA,NIFTY FMCG"
python3 scripts/sectors.py --data-dir candles/ --no-dhan --json > sectors.json
```
Sector index ids come from the Dhan instrument master (`--scrip-master`, auto-downloaded when reachable) or `~/.nse-trading/index_ids.json`. CSVs in `--data-dir` are named like `NIFTY_IT.csv`.

## What it computes
- Returns over 1 week, 1, 3 and 6 months, and each relative to the benchmark in percentage points.
- **RS score:** relative returns weighted 1W 10%, 1M 30%, 3M 40%, 6M 20%. Ranks the sectors.
- **RRG-style quadrant:** RS-ratio is the sector/benchmark line over its 50-session average (×100). RS-momentum is the RS-ratio against its value 10 sessions earlier. The usual rotation is clockwise: Improving → Leading → Weakening → Lagging. This is an approximation of JdK RRG, not the licensed formula.
- **Tone:** risk-on if two of the top three are cyclicals (Bank, Metal, Realty, Auto, PSU Bank, Energy, Fin Service, Pvt Bank, Infra), defensive if two are FMCG, Pharma, Healthcare or IT.

## Output
Lead with the tone and the leading and improving sectors, then the table. Sectors moving from Improving to Leading are the best hunting ground for stock setups (Phase 3 screeners). Sectors in Weakening are where to tighten stops. For option traders, a sector index with weekly options doesn't exist apart from Nifty and Sensex, so express sector views through stock options or futures in that sector.
