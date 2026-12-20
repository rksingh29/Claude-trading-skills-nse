---
name: nse-economic-calendar
description: List upcoming Indian market events - RBI MPC decisions, CPI, WPI, IIP, GDP, PMI, GST data, the Union Budget, Nifty, Bank Nifty and Sensex expiries, NSE holidays - plus the user's own events (FOMC, results, elections), and flag events that fall on or next to an expiry. Use when the user asks what's coming up this week, when the RBI policy or CPI is, whether an event clashes with expiry, or for an event-risk check before selling options.
---

# NSE Economic Calendar

## Run
```bash
python3 scripts/calendar_india.py                         # next 14 days
python3 scripts/calendar_india.py --days 45 --min-impact medium
python3 scripts/calendar_india.py --events my_events.csv  # date,event[,time,impact]
```

## Built in (as of December 2026)
- **RBI MPC decisions, FY 2026-27:**
  - Meetings are 6-8 Apr, 3-5 Jun, 3-5 Aug, 5-7 Oct and 2-4 Dec 2026, and 3-5 Feb 2027 (RBI schedule).
  - The decision comes on the last day of each meeting, around 10:00 IST.
  - FY 2027-28 dates are not built in yet. Add them with `--events` once the RBI publishes them, usually in March.
- **Union Budget:** 1 February. In an election year an interim Budget comes first, and the full Budget follows in July.
- **Recurring releases**, on their usual dates (approximate):

| Release | Usual date and time (IST) |
|---|---|
| CPI | ~12th, 16:00 |
| WPI | ~14th |
| IIP | ~28th |
| GDP | last working day of Feb, May, Aug and Nov |
| GST collections | 1st |
| Manufacturing PMI | 1st working day |
| Services PMI | 3rd working day |
| Trade balance | ~15th |

- **Index expiries:** Nifty and Sensex weekly, and the other index monthlies.
- **NSE holidays:** from `~/.nse-trading/holidays.txt`.

US events (FOMC, US CPI and payrolls), company results and elections are not built in. Search for them (when web search is available) or ask the user, then add them with `--events`.

## Output
Lead with high-impact events and any that sit on or next to an expiry, then the table. For option sellers, an RBI decision or CPI print within a day of expiry is when to cut size or hedge (see nse-vix-regime and nse-scenario-analyzer's `--preset rbi`). Recurring dates move. Say they are approximate, and confirm critical ones on rbi.org.in or mospi.gov.in.
