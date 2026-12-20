---
name: nse-fii-dii-flows
description: Analyse FII and DII positioning from NSE reports the user downloads, namely participant-wise F&O open interest (FII index futures long-short ratio, index call and put positions, Pro and Client positioning) and FII/DII cash market buying and selling, with day-on-day changes, 5 and 20-day totals and selling streaks. Use when the user asks what FIIs are doing, about FII long-short ratio, FII short covering, DII support, or institutional flows on Nifty.
---

# NSE FII / DII Flows

Dhan has no institutional flow data, so this works from NSE files the user downloads.

## Get the files
1. **Participant-wise OI** (daily, after about 7 PM IST): nseindia.com → All Reports → Derivatives → "F&O - Participant wise Open Interest". The file is `fao_participant_oi_DDMMYYYY.csv`. Keep NSE's file name, because the date is read from it. Ten or more days give trends.
2. **FII/DII cash activity:** nseindia.com → Reports → FII/DII trading activity. Save it as CSV. Either NSE's layout (Category, Date, Buy Value, Sell Value, Net Value) or a simple `Date, FII Net, DII Net` sheet works. Values are in Rs crore.

If the user only has a screenshot or pasted numbers, write them into a CSV in one of these layouts first.

## Run
```bash
python3 scripts/flows.py --participant-oi "reports/fao_participant_oi_*.csv"
python3 scripts/flows.py --cash fii_dii.csv
python3 scripts/flows.py --participant-oi "reports/*.csv" --cash fii_dii.csv --json > flows.json
```

## How to read it
- **FII index futures long %** = long / (long + short) contracts. Below about 25% is a heavy, crowded short: sharp short-covering rallies are common from there. Above about 65% is heavily long. The trend over 5 to 10 days matters more than one day.
- **Options bias** = (call long − call short) − (put long − put short) in index options. Positive means bullish exposure (long calls, short puts). Clients and Pros are usually the other side of FIIs.
- **Cash flows:** FII selling absorbed by DII buying is the pattern since 2021. Look at the 20-day net of both together.
- The regime score maps FII futures long % (20% → 0, 80% → 100) and the 20-day combined cash flow, averaged.

## Output
Lead with the label and the two or three reasons, then the participant table and cash totals. Flows are context, not timing: FIIs can stay short for weeks. Data is end of day. Feed `--json` to nse-exposure-coach.
