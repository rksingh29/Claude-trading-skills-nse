---
name: nse-scenario-analyzer
description: Stress-test a book of NSE positions (index and stock options, futures and shares) with a P&L grid for Nifty moves, IV shocks and days forward, plus presets for Budget day, RBI policy, election results and a crash, and current delta, vega and theta in rupees. Use when the user asks what happens to their positions if Nifty falls 3%, before an event, how much they lose in a gap down, or for a what-if or stress test.
---

# NSE Scenario Analyzer

## Positions file
`book.csv`:
```
underlying,type,qty,strike,expiry,entry,iv,beta,price
NIFTY,PE,-130,25500,2026-12-29,62,14,,
NIFTY,PE,130,25200,2026-12-29,28,15,,
NIFTY,FUT,65,,,26050,,,
RELIANCE,EQ,200,,,1480,,1.05,1510
```
- **qty:** units (lots × lot size). Positive is long, negative is short.
- **iv:** in % for options.
- **beta:** versus Nifty, for stocks (default 1).
- **price:** the current price, for futures and stocks.

If the user describes positions in words, write this file for them and confirm it.

## Run
```bash
python3 scripts/scenario.py --positions book.csv --spot NIFTY=26000
python3 scripts/scenario.py --positions book.csv --spot NIFTY=26000 --moves -8,-5,-3,0,3,5 --iv-shifts -5,0,5,10 --days 2
python3 scripts/scenario.py --positions book.csv --spot NIFTY=26000,BANKNIFTY=59000 --preset election
```
Presets:

| Preset | Scenario |
|---|---|
| budget | ±4% moves with an IV crush |
| rbi | ±1.5% moves |
| election | −10% to +5% with an IV crush |
| crash | −15% to −3% with IV up to +30 points |

Bank Nifty moves 1.2× Nifty (`--bank-beta`). Stocks move by their beta.

## Output
Lead with the worst case (rupees, move and IV) and the rupee greeks, then the grid with rows for IV shifts and columns for Nifty moves. Flag unhedged short options: their loss keeps growing beyond the grid. It is a Black-Scholes model with a flat IV shift per position. Real gaps, skew changes and illiquid strikes make tails worse, so say that the worst case is a floor on the loss, not a ceiling. To reduce risk, suggest hedges in nse-options-strategy-advisor and size changes in nse-position-sizer.
