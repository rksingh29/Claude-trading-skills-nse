# Backtesting pitfalls specific to NSE F&O

## Structural breaks: split the sample at each of these
| Date | Change | Why it matters |
|---|---|---|
| 1 Oct 2024 | STT on options sell premium 0.0625% -> 0.1% | Scalping edges shrink; re-cost older trades |
| 20 Nov 2024 | One weekly index per exchange; Bank Nifty, FinNifty and Midcap weeklies end | Bank Nifty weekly strategies have no live equivalent |
| 1 Sep 2025 | Nifty weekly expiry moves Thursday -> Tuesday | "Expiry-day" and "day before expiry" rules shift by weekday |
| 31 Dec 2025 | Lot sizes cut (Nifty 75->65, Bank Nifty 35->30) | Rupee P&L per lot changes; compare in points or R |
| 1 Apr 2026 | STT: options 0.15% of premium, futures 0.05% | Highest cost regime so far; use it for forward estimates |

A strategy that only worked before one of these dates is not evidence for today.

## Costs
- Charges are per order and on premium, so cheap far-OTM options carry the largest cost drag as a percentage. Run `evaluate.py` with the real charges.
- Slippage: ATM Nifty weekly options usually trade 0.05-0.5 points wide in calm markets but widen sharply at 9:15-9:20, around news and in the last hour of expiry. Bank Nifty monthly options are wider than Nifty weeklies. Test at 2x and 3x slippage; an edge that only survives at 1x is an execution bet.
- An ITM long option held to expiry pays STT on intrinsic value at exercise. Backtests that settle at expiry must include this.

## Data
- **Look-ahead bias**: using a candle's close or high to decide an entry inside that same candle; using the day's VIX or the final OI before it was published.
- **Expired-contract data**: Dhan's `/charts/rollingoption` gives expired options by ATM offset (ATM, ATM+1...). That differs from a fixed-strike history; make sure the backtest trades what it says.
- **Survivorship**: the stock F&O list changes (new additions each quarter, exclusions, ban-period stocks). A stock-options backtest on today's list overstates results.
- **Holidays and special sessions**: Muhurat trading, budget-day Saturday sessions and holiday-shifted expiries put unusual days in the sample.

## Robustness checks
1. At least 100 trades; 30 is the minimum before saying anything.
2. Split the sample in half by time (in-sample vs out-of-sample). Expect the second half to be worse, but still positive.
3. Vary each parameter by +/-20%. A good strategy degrades smoothly; a fragile one falls off a cliff.
4. Plan capital for the bootstrap 95th-percentile drawdown, not the single historical drawdown.
5. Break results down by weekday and by expiry versus non-expiry days. Many Nifty option edges are concentrated in one or two days.
