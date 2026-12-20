---
name: nse-intraday-oi-monitor
description: Classify intraday open-interest build-up (long build-up, short build-up, short covering, long unwinding) on Nifty, Bank Nifty or stock futures from Dhan intraday candles with OI, and strike-wise option OI changes (call writing, put writing, unwinding) from option chain snapshots, with likely support and resistance. Use when the user asks what OI data says today, whether there is long or short build-up, where writers are adding, or for an intraday OI read.
---

# NSE Intraday OI Monitor

## Futures OI build-up
```bash
python3 scripts/oi_monitor.py futures --underlying NIFTY --interval 5        # front-month future via Dhan
python3 scripts/oi_monitor.py futures --underlying BANKNIFTY --interval 15
python3 scripts/oi_monitor.py futures --csv nifty_fut_5m.csv                 # datetime,open,high,low,close,volume,oi
```
Dhan's `/charts/intraday` returns OI for derivatives when `oi=true`. The front-month contract comes from the instrument master (`--scrip-master`, auto-downloaded when reachable). `--date` reviews an earlier session (Dhan keeps intraday data for a limited window).

## Option chain OI build-up
```bash
python3 scripts/oi_monitor.py chain --chain now.csv                  # vs yesterday's close OI and price
python3 scripts/oi_monitor.py chain --chain 1400.csv --before 0930.csv
```
Chain CSVs come from `fetch_chain.py` in nse-options-strategy-advisor. Dhan's chain includes the previous day's OI and close, so one snapshot already gives a day-on-day read. Two snapshots give the change since the earlier one.

## Classification
| Price | OI | Futures | Options |
|---|---|---|---|
| up | up | Long build-up | Long build-up (buyers) |
| down | up | Short build-up | Writing |
| up | down | Short covering | Short covering |
| down | down | Long unwinding | Long unwinding |
Moves under `--min-price-pct` (0.05%; ×10 for option premiums) or `--min-oi-pct` (0.3%) are Neutral.

## Output
Lead with the session signal and the last-N-bars signal for futures, or with the writing read for options (where writers are adding, which side adds more). Name the strikes with the heaviest call and put writing as likely resistance and support. OI is one input: it confirms or questions a price move, it doesn't predict one. On expiry day, OI falls through the session as positions close, so unwinding readings are expected and mean less.
