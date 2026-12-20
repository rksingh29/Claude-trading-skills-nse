---
name: nse-exit-manager
description: Check open NSE option, futures or equity positions against exit rules and say EXIT, TRAIL, TIGHTEN or HOLD for each, with the reason. Rules cover the premium stop, target, trailing stop, underlying-level invalidation, intraday square-off time, the expiry-day cut-off for long options, max hold time and theta drag. Uses Dhan LTP or prices the user gives. Use when the user asks "should I exit?", "check my positions" or "where should my trailing stop be?", or when monitoring intraday trades.
---

# NSE Exit Manager

Applies the user's own exit plan consistently. It advises only and never places, modifies or cancels orders. The user acts in Dhan.

## Inputs
1. **Positions file** (JSON list). Build it from what the user says or from nse-trade-journal's open trades. Fields:
   `id, contract, instrument (option|future|equity), side, qty, entry, entry_time, stop, target, trail_pct or trail_points, trail_after_pct, high_water, spot_invalidation {"below": x} or {"above": x}, max_hold_minutes, expiry, intraday (default true), security_id, segment`.
2. **Prices**, from one of:
   - the Dhan connector, if it's in the session: fetch LTPs and write `quotes.json` as `{"<id>": ltp, "SPOT": spot}`;
   - `--live`, which uses the Dhan API with `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN` and needs `security_id` on each position;
   - prices the user gives, written to `quotes.json`.

## Run
```bash
python3 scripts/check_exits.py --positions positions.json --quotes quotes.json
python3 scripts/check_exits.py --positions positions.json --live --update        # saves new high-water and trailed stop
python3 scripts/check_exits.py --positions positions.json --quotes q.json --now 2026-12-22T14:40 --square-off 15:10 --expiry-cutoff 14:00
```

## Rule order (first match wins)
1. Stop hit.
2. The underlying crossed the invalidation level (the thesis is wrong even if the premium stop wasn't hit).
3. Target reached.
4. Trailing stop hit. It arms once profit reaches `trail_after_pct`, then trails by `trail_pct` of the high-water price or by `trail_points`.
5. Intraday square-off time (default 15:15; Dhan's auto square-off is a little later and costs extra).
6. Expiry day, long option, after the cut-off (default 14:30).
7. Max hold time reached.
8. TIGHTEN: a long option still below entry after half its planned hold, losing time value.

If no rule fires and the trailing stop moved, the action is **TRAIL** with the new stop to set in Dhan.

## How to report
List EXIT actions first, each with the reason and rupee P&L. Then list TRAIL actions with the exact new stop. Keep HOLDs to one line. Don't change the user's stop or target unless they ask, except to give the trailing value they configured. Remind them to move the stop in Dhan themselves.

## From a plan.json
`python3 scripts/check_exits.py --plan --ltp 26150` (or `--live`) treats the latest `~/.nse-trading/plan.json` as one position: quantity from the sizer, stop and target from the plan, option expiry, and a spot invalidation when the plan has underlying levels. With `--update`, the result, high-water mark and any trailed stop are saved in the plan's `exit` section, and the next check uses them.
