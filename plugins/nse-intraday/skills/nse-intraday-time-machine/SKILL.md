---
name: nse-intraday-time-machine
description: Monte Carlo replay of the rest of today's NSE session for one futures, options or stock trade plan, resampled from the instrument's own recent 5-minute bars. Gives the odds of hitting the target first, the stop first, or still being open at the 15:15 square-off, expected R, a price fan and, for ORB plans, the same rule re-run on past sessions. Reads plan.json from the ORB scanner or breakout planner, or flags. Use when the user asks "what are the odds this trade hits target before stop today", wants to stress a Nifty or Bank Nifty intraday plan, or compare stops and targets. Never places orders.
---

# NSE Intraday Time Machine

Replays the rest of today thousands of times for one trade plan and counts how it ends. Analysis only: it never places an order.

## When to use
- "My Nifty futures long is at 26080, stop 26010, target 26220. Odds of target before stop by 15:15?"
- "Is a 2R target realistic for this Bank Nifty ORB at 11 am?"
- "Run the time machine on my plan." (reads ~/.nse-trading/plan.json)
- "Nifty 26100 CE bought at 120, stop 95, target 170, IV 13: what are the odds?"

## How to run
```bash
python3 scripts/timemachine.py                                   # latest plan.json, now, live Dhan bars
python3 scripts/timemachine.py --plan ~/.nse-trading/plans/ID.json --replays 20000 --write
python3 scripts/timemachine.py --symbol NIFTY --instrument future --side long --entry 26080 --stop 26010 --target 26220
python3 scripts/timemachine.py --symbol NIFTY --instrument option --strike 26100 --option-type CE --expiry 2026-12-22 \
        --iv 13 --side long --entry 120 --stop 95 --target 170
python3 scripts/timemachine.py --csv-dir bars/ --date 2026-12-18 --now 10:05 ...    # offline, replay a past day
```
`--write` saves the result into the plan. `--seed` makes runs repeatable. `--json` for raw output.

## How it works
1. **Pool**: every full 5-minute session of the last `--sessions` (60) days becomes bar ratios filed by time of day.
2. **Replay**: from `--now` to 15:15, each bar is drawn from past sessions at the same time of day (± `--window` 2 bars) and scaled to the current price.
3. **Fills**: an untriggered plan fills when price trades through the entry before its cut-off, at the bar open if it gaps. When a bar touches both stop and target, the stop counts. Gaps through the stop fill at the open.
4. **Options**: the underlying is simulated and the option repriced with Black-Scholes at the plan IV, with time decay. Levels are on the premium unless the plan has `underlying_levels`.
5. **History**: ORB plans also get the same rule re-run on each past session.

Verdict: FAVOURABLE (expected ≥ +0.15R and target-first ≥ stop-first), UNFAVOURABLE (≤ −0.1R), COIN FLIP, or NO TRADE.

## Notes
- It resamples the instrument's own recent behaviour. It is not a forecast, and it misses news, events and regime changes.
- It needs at least 15 past full sessions of 5-minute bars.
- Not tested live yet: Dhan intraday candles need a first run on your machine.
- With a sized plan it also shows rupee risk, expected P&L and charges.
