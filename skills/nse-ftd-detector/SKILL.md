---
name: nse-ftd-detector
description: Track follow-through days (FTD), rally attempts, failed rallies and distribution days on Nifty 50, Nifty 500 or Bank Nifty using O'Neil's method tuned for Indian indices, with volume from index ETFs such as NIFTYBEES. Use when the user asks whether a Nifty correction has bottomed, whether a rally is confirmed, whether to start buying again, or how many distribution days the market has.
---

# NSE Follow-Through Day Detector

## Run
```bash
python3 scripts/ftd.py                                   # Nifty 50 with NIFTYBEES volume
python3 scripts/ftd.py --index "NIFTY BANK"              # BANKBEES volume
python3 scripts/ftd.py --index "NIFTY 500" --min-gain 1.0
python3 scripts/ftd.py --data-dir candles/ --no-dhan --json > ftd.json
```

## Method
- **Correction:** a close at least `--min-correction` (5%) below the 52-week closing high.
- **Rally attempt:** day 1 is the first up close after the correction low. A trade below that low resets the count.
- **Follow-through day:** on day 4 to 12 of the attempt, a close up at least `--min-gain` (1.2%) on volume above the prior session.
- **Failure:** a close below the rally low after the FTD.
- **Distribution day:** a close down 0.2% or more on higher volume than the day before, counted over 25 sessions; it drops off once the index rallies 6% above it. Five or more is a warning.

Nifty is less volatile than the Nasdaq, so the 1.2% default is lower than O'Neil's 1.5-1.7%. Use 1.5% for Midcap and Smallcap indices.

**Volume:** Dhan's index candles have no volume. The script uses the ETF that tracks the index (NIFTYBEES, BANKBEES, JUNIORBEES, ITBEES, PSUBNKBEES), which needs the instrument master to resolve. A `volume` column in a `--data-dir` CSV also works. Without either, the FTD and distribution tests are price-only and the output says so; mention that to the user.

## Output
Lead with the status (confirmed uptrend, correction, rally attempt day N, FTD on date, or FTD failed), then the distance from the high, the distribution-day count and the rally low that must hold. Most FTDs that lead to real up-legs come on days 4-7. An FTD is permission to start buying in small size, not a signal to go all in, and roughly a third to a half of FTDs fail. Feed `--json` to nse-exposure-coach.
