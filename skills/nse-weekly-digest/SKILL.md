---
name: nse-weekly-digest
description: Produce a weekly trading review from the NSE trade journal - net P&L after charges, win rate, R, profit factor, best and worst trades, comparison with the previous four weeks, breakdowns by setup, underlying and weekday, process checks (missing stops, losses beyond 1R, oversized risk, overtrading, revenge trades) and next week's expiries. Use for a weekly review, "how was my week", a Friday or weekend recap, or a trading performance digest.
---

# NSE Weekly Digest

Reads the same journal as nse-trade-journal (`~/.nse-trading/journal.csv` by default). It needs no network.

## Run
```bash
python3 scripts/digest.py                                 # this week (Mon-Fri, IST)
python3 scripts/digest.py --week-of 2026-12-14
python3 scripts/digest.py --capital 500000 --risk-pct 1 --max-trades-day 6 --json
```
Pass `--capital` and `--risk-pct` to check trades against the risk budget.

## Process checks
- **No stop:** trades logged without a stop.
- **Beyond 1.2R:** losses bigger than 1.2R, meaning the stop wasn't honoured or the price gapped through it.
- **Oversized risk:** risk more than 10% above the budget.
- **Overtrading:** more trades in a day than `--max-trades-day`.
- **Revenge trades:** trades opened within 15 minutes of a losing close.

## Output
Write it as a short review a coach would give:
1. One line on the result versus the last four weeks.
2. What worked: the best setup, with numbers.
3. What cost money: the worst setup or weekday, and how much.
4. Process breaches, without judgement.
5. One concrete focus for next week.
6. Next week's expiries and open positions.

Charges as a share of gross P&L are worth calling out when above 20%; it is common in option buying. For event risk next week, add nse-economic-calendar. For a deeper single-trade review, use `journal.py postmortem`.
