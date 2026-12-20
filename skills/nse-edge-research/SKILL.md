---
name: nse-edge-research
description: Turn a trading idea into a testable hypothesis and test it on NSE daily candles with an event study (forward returns after a condition versus the unconditional baseline, after costs, with t-stats, win rate, half-sample and by-year stability), and give a verdict of candidate edge, no edge or insufficient data. Use when the user asks whether a pattern works on Nifty or NSE stocks, wants to test a setup idea, asks "is there an edge in...", or wants trade ideas to research.
---

# NSE Edge Research

## Step 1: write the hypothesis down first
Use `references/hypothesis_template.md`. Before any test, state:
- the condition
- the expected direction and holding period
- why it should work (who is on the other side)
- what result would kill the idea

Ideas tied to Indian market structure are worth trying first:
- **Expiry days:** Nifty on Tuesday, Sensex on Thursday.
- **Monthly expiry week** for Bank Nifty.
- **Big FII cash days:** FII flows from nse-fii-dii-flows.
- **Events:** gaps after US sessions, results-day reactions (nse-earnings-reaction), RBI days and Budget day.

## Step 2: test
```bash
python3 scripts/event_study.py --symbols NIFTY --signal "gap <= -1"
python3 scripts/event_study.py --symbols NIFTY,BANKNIFTY --signal "rsi2 < 10 and close > sma200" --horizons 1,3,5
python3 scripts/event_study.py --universe nifty50 --signal "ret_1d >= 4 and vol_x20 >= 2" --cost-bps 25
python3 scripts/event_study.py --symbols NIFTY --signal "dow == 1" --side short --entry next_open
```
- **Features:** open, high, low, close, volume, ret_1d, ret_5d, gap, range_pct, sma20/50/200, rsi2, rsi14, atr_pct, vol_x20, dist_high_52w, dow (0 = Mon), month, day_of_month. Combine them with `and`, `or`, `not` and comparisons. The expression is parsed safely, and nothing else is allowed.
- **Costs:** `--cost-bps` is the round trip. Use about 5-10 for index futures and 25 or more for stock delivery.
- **History:** 5 years by default (`--years`). Candles come from `--data-dir`, the cache or Dhan.

## Verdict rules
**CANDIDATE EDGE** needs all of these at one horizon or more:
- 30 or more events
- a mean above zero after costs
- t of 2 or more against the baseline
- a positive mean in both the first and second half of the sample

Otherwise the verdict is NO EDGE, or INSUFFICIENT DATA when every horizon has fewer than 30 events.

## Output
Lead with the verdict and the horizon that carries it, then the table. Always say how many variations were tried in the conversation, since each try raises the false-positive risk. A candidate is only a candidate: next, run it out of sample (a later period or other symbols), then as rules in nse-backtest-expert with real trades and Indian charges.
