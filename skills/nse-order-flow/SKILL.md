---
name: nse-order-flow
description: Order-flow check for an NSE/BSE intraday signal from Dhan data. Reads market depth (bid/ask queue imbalance and spread), estimates volume delta from 1-minute bars, and checks VWAP and OI build-up, then says whether the flow CONFIRMS, is NEUTRAL or runs AGAINST a long or short. Use before taking an ORB or breakout entry, or when asked about order flow, buying or selling pressure, delta or market depth on Nifty, Bank Nifty, Sensex futures or a stock. Never places orders.
---

# NSE Order Flow

A last check before an intraday entry: is the flow behind the signal? Analysis only, read-only.

## How to run
```bash
python3 scripts/order_flow.py --from-plan                 # the plan's instrument and side; adds an order_flow section
python3 scripts/order_flow.py --symbol NIFTY --side long  # front-month future, live from Dhan
python3 scripts/order_flow.py --quote quote.json --bars bars.csv --side short   # offline
```
`--minutes` sets the window of 1-minute bars (default 15). Add `--json` for machine-readable output.

## What it measures
| Signal | From | Counts |
|---|---|---|
| Volume delta | 1-minute bars: each bar's volume split by where it closed in its range | +1 / -1 beyond ±10% of volume |
| VWAP | today's bars | +1 above for a long, below for a short |
| OI build-up | futures OI over the window | +1 fresh positions with the move, -1 against |
| Queue imbalance | Dhan quote: total buy vs sell quantity | ±0.5 beyond ±15% (orders can be pulled) |

CONFIRMS at +1.5 or more, AGAINST at -1 or less, NEUTRAL in between. A spread wider than 15 bps is flagged.

## Limits
Dhan's REST API has no tick-by-tick trades, so the delta is a bar-based estimate rather than a true trade-by-trade delta. Index spot has no volume, so the check runs on the front-month future.
