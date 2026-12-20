---
name: nse-vix-regime
description: Read the India VIX regime (level, 1-year percentile, direction, spikes), compare it with Nifty's realised volatility, give the implied 1-day, 1-week and 1-month Nifty move, and build the ATM IV term structure across expiries from Dhan option chains. Says whether conditions favour option selling or buying. Use when the user asks about India VIX, whether IV is high or low, whether to sell or buy premium, or the expected Nifty range.
---

# NSE VIX Regime

## Run
```bash
python3 scripts/vix.py                                     # India VIX and Nifty from Dhan
python3 scripts/vix.py --fetch-chains 3 --underlying NIFTY # add the term structure (3 s per chain)
python3 scripts/vix.py --chains near.csv next.csv monthly.csv   # chain CSVs from nse-options-strategy-advisor
python3 scripts/vix.py --data-dir candles/ --no-dhan --json > vix.json
```
India VIX resolves to Dhan IDX_I security id 21 unless the instrument master or `~/.nse-trading/index_ids.json` says otherwise. CSV names: `INDIA_VIX.csv`, `NIFTY_50.csv`.

## Bands (convention, override with `--bands 11,14,18,24`)
| VIX | Band |
|---|---|
| <11 | Very low (complacent) |
| 11-14 | Low |
| 14-18 | Normal |
| 18-24 | Elevated |
| 24+ | High (stress) |
The 1-year percentile matters more than the level, because the "normal" range shifts over the years.

## Premium-selling call
- **avoid:** VIX spiking (1-day +15% or 5-day +30%) or the term structure inverted (near-dated IV above far-dated), which usually means an event or stress.
- **favourable:** VIX at or above the 60th percentile, not rising, and above Nifty's 20-day realised volatility.
- **caution:** VIX at or below the 20th percentile, or below realised volatility: little edge in selling.
- **neutral:** otherwise.

Implied 1-SD move = spot × VIX/100 × √(days/252). About 68% of outcomes fall inside it under a normal model, and Nifty's tails are fatter than that.

## Output
Lead with VIX, its band and percentile, and the premium-selling call with its reason. Then the implied moves and the term structure. Name known events within the window (RBI policy, Budget, US Fed, state or general election results) when the user mentions them, since VIX usually rises into events and collapses after. Feed `--json` to nse-exposure-coach and use the implied move when placing short strikes in nse-options-strategy-advisor.
