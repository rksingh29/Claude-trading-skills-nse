---
name: nse-options-strategy-advisor
description: Read a live Nifty, Bank Nifty, FinNifty, Midcap Nifty or Sensex option chain from Dhan and build or compare option strategies (spreads, straddles, strangles, iron condors, iron flies, or custom legs) with real strike prices, breakevens, max profit and loss, probability of profit, net greeks and Indian charges. Also reports PCR, max pain, OI walls, ATM IV, expected move and skew. Use for any NSE option chain reading or option strategy question.
---

# NSE Options Strategy Advisor

Works from a real chain: Dhan live, or a chain CSV the user supplies. Strategies are priced at actual strikes and bid/ask mids, never at made-up premiums.

## Step 1: get the chain
Try these in order:
1. **Dhan connector in this session** (tools named `dhan`): fetch the option chain and expiry list there, then write the rows to a CSV with columns `spot,expiry,strike,option_type,ltp,iv,delta,gamma,theta,vega,oi,prev_oi,volume,bid,ask`.
2. **Dhan API credentials** (`DHAN_CLIENT_ID`, `DHAN_ACCESS_TOKEN` in the environment or `~/.nse-trading/dhan.env`):
   ```bash
   python3 scripts/fetch_chain.py --underlying NIFTY --list-expiries
   python3 scripts/fetch_chain.py --underlying NIFTY --expiry nearest --out nifty.csv
   ```
   `--expiry` accepts `nearest`, `next`, `monthly` or a date. Dhan allows one chain request every 3 seconds; the client waits for you.
3. **A file from the user**, such as an exported chain CSV. `load_chain` accepts common column names (CALL/PUT, last_price, implied_volatility, open_interest).

If none of these work (for example, the sandbox blocks api.dhan.co), say so and ask for a CSV. Never invent premiums.

## Step 2: read the chain
```bash
python3 scripts/chain_stats.py --chain nifty.csv
```
Gives ATM, ATM IV, the straddle and the 1-SD expected move, PCR by OI and by volume, max pain, the top 3 call and put OI walls, OI change leaders and put-call skew, with a plain-language read.

## Step 3: build or compare strategies
```bash
# by template (offsets in strike steps from ATM)
python3 scripts/strategy.py --chain nifty.csv --underlying NIFTY --strategy iron_condor --short-offset 4 --wing 2 --lots 1
# by market view: runs 3 fitting templates side by side
python3 scripts/strategy.py --chain nifty.csv --underlying NIFTY --view bullish
# custom legs
python3 scripts/strategy.py --chain nifty.csv --underlying NIFTY --legs "SELL CE 26300, BUY CE 26500, SELL PE 25700, BUY PE 25500"
```
Templates: long_call, long_put, bull_call_spread, bear_put_spread, bull_put_spread, bear_call_spread, long_straddle, short_straddle, long_strangle, short_strangle, iron_condor, iron_butterfly. Views: bullish, bearish, neutral, volatile.

## Step 4: turn an index signal into an option trade
When nse-orb-scanner or nse-breakout-planner has written an index plan.json, convert it:
```bash
python3 scripts/option_plan.py --from-plan                       # buy CE (long signal) or PE (short), ATM
python3 scripts/option_plan.py --from-plan --strike itm1         # one strike in the money
python3 scripts/option_plan.py --from-plan --mode sell           # naked sell in the signal's direction, intraday only
python3 scripts/option_plan.py --from-plan --mode spread --wing 2   # credit spread, may be held overnight
```
- **Levels:** the index stop and target are moved onto the premium with the chain's delta and gamma, measured from the live spot.
- **Buying:** the premium stop is capped at 40% of the premium.
- **Naked shorts:** always intraday, squared off at 15:15. A position held overnight must be hedged, which means using `--mode spread`.
- **Spreads:** stop at 2x the credit, take profit at 60% of the credit, and close on expiry day after 14:30.
- **Expiry:** `auto` skips the expiring series on expiry day.

Then size it with `nse-position-sizer plan`. Short margin is estimated unless you pass `--margin-per-lot`. Manage the trade with `nse-exit-manager --plan`.

## Choosing a structure
Match the structure to the view and to IV:
- High ATM IV relative to its recent range, with a range-bound view: credit structures with defined risk (iron condor, iron fly, credit spreads).
- Low IV with an expected breakout: debit spreads or long straddles and strangles.
- Directional view: a debit spread when IV is high, a long option when IV is low and the move is expected soon.
- Put short strikes beyond the 1-SD expected move or behind a large OI wall, and state which one you used.
- Within a day of expiry, gamma dominates and theta is nearly gone, so recommend smaller size.

## NSE specifics (as of December 2026)
- Index options are European and cash-settled. Only Nifty (NSE, Tuesday) and Sensex (BSE, Thursday) have weekly expiries. Bank Nifty, FinNifty and Midcap Nifty are monthly, expiring on the last Tuesday. Holidays move an expiry to the previous trading day, and `fetch_chain.py --list-expiries` gives the real dates.
- Lot sizes: NIFTY 65, BANKNIFTY 30, FINNIFTY 60, MIDCPNIFTY 120, SENSEX 20. Override with `--lot-size` or `$NSE_LOT_SIZES`.
- An ITM long option held to expiry pays STT at 0.15% of intrinsic value. Closing it before expiry is usually cheaper.
- The probability of profit is risk-neutral, computed from ATM IV under a lognormal model. It is not a forecast. Present it as "the market-implied chance".

## Output
For each strategy: the legs with prices, net credit or debit, max profit and loss (or "unlimited"), breakevens, PoP, net greeks per day, and estimated charges. Lead with the recommendation and one line on why, then the table. Call out undefined risk and wide bid-ask spreads.

The skill doesn't place orders. To size a strategy against capital, use nse-position-sizer. To set exits, use nse-exit-manager.
