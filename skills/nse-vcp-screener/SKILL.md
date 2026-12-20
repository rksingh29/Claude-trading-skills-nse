---
name: nse-vcp-screener
description: Screen NSE stocks (Nifty 50, Nifty 500, the F&O list or any list) for Mark Minervini's volatility contraction pattern - the 8-point trend template plus a base of progressively shallower pullbacks with volume drying up - and report the pivot, stop and risk for each setup. Use when the user asks for VCP setups, Minervini-style or SEPA breakout candidates, tight bases or stocks near a pivot.
---

# NSE VCP Screener

## Run
```bash
python3 scripts/vcp.py                                    # Nifty 50 + Nifty 500
python3 scripts/vcp.py --universe nifty50
python3 scripts/vcp.py --universe fno --max-last-contraction 10
python3 scripts/vcp.py --symbols DIXON,TRENT --data-dir candles/ --no-dhan
python3 scripts/vcp.py --json > vcp.json                  # feed to nse-breakout-planner
```
Universes and data sources are the same as nse-relative-strength (`nifty50`, `nifty500`, `fno`, a file, or a comma list). Each stock needs 200+ sessions.

## Rules
**Trend template (all 8):** price above the 150 and 200-DMA; 150 above 200-DMA; 200-DMA rising for a month; 50-DMA above 150 and 200; price above 50-DMA; at least 25% above the 52-week low; within 25% of the 52-week high; RS rating 70+ within the universe.

**Base**, from the highest high of the last 120 sessions:
- swing pullbacks found with a 4% zigzag on highs and lows
- 2+ pullbacks, each shallower than the previous (10% tolerance), the first at most 35%, the last at most 12%
- volume dry-up: 10-day average below 0.8 × the 50-day average
- price within 5% below the pivot, or up to 5% above it (breaking out)
- 20-day average turnover of at least Rs 5 crore

**Pivot** = the high of the last pullback; **stop** = its low. Every threshold is a flag (`--help`).

## Output
Lead with the number of setups and the closest to their pivots, then the table with the contraction sequence (for example 22% → 11% → 5%). List near misses separately. A VCP is a setup, not a signal: the entry is a move through the pivot on volume at least 40-50% above average. Check the market regime (nse-exposure-coach) first, since most breakouts fail in corrections. Then plan entries with nse-breakout-planner.
