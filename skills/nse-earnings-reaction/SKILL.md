---
name: nse-earnings-reaction
description: Measure how NSE stocks reacted to quarterly results (gap, reaction-day move, volume, close location) and the drift over the following 5, 10 and 20 sessions, find current post-earnings-announcement drift (PEAD) candidates, and summarise historical drift by reaction size. Use when the user asks which stocks reacted well to results, about results-day gaps, earnings momentum, PEAD, or whether to buy after results.
---

# NSE Earnings Reaction

## Step 1: results dates
`results_dates.csv` with `symbol,date[,time]`. Time can be `pre`, `during`, `post` or an IST time like `16:45`. NSE's Corporate filings → Financial results export works directly (it has a "Broadcast Date/Time" column). Results after 15:30 IST react the next session.

## Step 2: run
```bash
python3 scripts/earnings.py --events results_dates.csv
python3 scripts/earnings.py --events results_dates.csv --days 10 --min-gap 4 --min-volx 2
python3 scripts/earnings.py --events results_dates.csv --data-dir candles/ --no-dhan --json
```
Include past quarters in the file to get the drift statistics. Candles come from `--data-dir`, the cache or Dhan (about 2 years by default, `--history-days`).

## PEAD candidate rules
Within the last 10 sessions: a reaction-day move of 4%+ (either way) on 2x+ the 50-day volume, a close in the outer half of the day's range, and the reaction day's low (long) or high (short) not yet broken. The reaction-day low or high is the natural stop.

## Output
Lead with the candidates, then the biggest recent reactions, then the drift table by reaction bucket. Note that the drift table comes from the user's own events and is only as good as its sample size: under about 20 events per bucket, call it anecdotal. Results season in India peaks mid-January, mid-April, mid-July and mid-October; outside it, expect few candidates. Plan entries with nse-breakout-planner.
