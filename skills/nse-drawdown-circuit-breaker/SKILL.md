---
name: nse-drawdown-circuit-breaker
description: Decide whether an NSE trader should trade today (ALLOW, REDUCE size or HALT) from journal P&L net of charges, using daily, weekly and monthly loss limits, a consecutive-loss cooldown, a max-trades-per-day limit and open-position risk. Use before taking a new trade, after a loss, or when the user asks "can I still trade today?", "how much can I risk now?" or "have I hit my loss limit?"
---

# NSE Drawdown Circuit Breaker

Enforces the user's own risk rules from the trade journal (nse-trade-journal). It doesn't need a network connection or an API.

## Run
```bash
python3 scripts/check.py --capital 500000
python3 scripts/check.py --capital 500000 --daily-loss-pct 1.5 --max-consecutive-losses 2
python3 scripts/check.py --capital 500000 --rules ~/.nse-trading/circuit_rules.json --json
```

| Rule | Default |
|---|---|
| Daily net loss limit | 2% of capital |
| Weekly (Mon to today) | 5% |
| Monthly (1st to today) | 8% |
| Consecutive losing trades today | 3, then stop for the day |
| Trades opened per day | 6 |
| Halve size once a limit is this far used | 50% |

Open trades count their planned risk (entry-to-stop) against the remaining daily budget. Dates are IST.

## Decisions
- **ALLOW**: trade normally. Report the max new risk for today in rupees.
- **REDUCE**: a limit is at least half used. Trade at half size; pass `size_factor` to nse-position-sizer as half the usual `--risk-pct`.
- **HALT**: a limit was hit, or the losing streak or trade count was reached. No new trades today.

State the decision first, in one line with the reason, then the table. On HALT, don't help the user find a way around the rule within the same day. If the user wants to change a rule, suggest doing it outside market hours and saving it in the rules file, so the change is deliberate.

This tool records and advises. It does not block orders at the broker. Dhan's own kill switch and P&L-based exit can enforce a hard stop at the broker level.

## Checking one plan.json
`python3 scripts/check.py --capital 500000 --plan` also checks the latest `~/.nse-trading/plan.json` (or `--plan PATH`) and saves a `risk_check` into it: **PASS** (fits today's remaining risk), **REDUCE** (too big, or not yet cut to the size factor; shows the largest quantity that fits), or **BLOCK** (HALT today). Run it after `size.py plan`, or before it so the sizer picks up the size factor.
