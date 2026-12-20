---
name: nse-volatility-target-sizer
description: Size NSE stock, ETF or index-futures positions so each carries the same annualised volatility (or the whole book hits a volatility target using correlations), from realised 20-day, 60-day and EWMA volatility or India VIX, with share counts or F&O lots. Use when the user asks for volatility-based or risk-parity sizing, how much of each stock to hold for equal risk, or how many Nifty or Bank Nifty futures lots fit a volatility budget.
---

# NSE Volatility-Target Sizer

## Run
```bash
python3 scripts/voltarget.py --symbols RELIANCE,TCS,HDFCBANK,ITC --capital 1000000 --target-vol 10
python3 scripts/voltarget.py --symbols NIFTY,BANKNIFTY --capital 2000000 --target-vol 15 --futures --use-vix --max-leverage 0
python3 scripts/voltarget.py --symbols RELIANCE,TCS,INFY --capital 1000000 --portfolio-vol 12
```
Candles come from `--data-dir`, the cache or Dhan.

## Method
- **Volatility used:** the highest of 20-day, 60-day and EWMA (λ 0.94) realised volatility, annualised. Taking the highest keeps a calm stretch from oversizing the position. With `--use-vix`, Nifty also uses India VIX when it is higher.
- **Per position:** notional = capital ÷ N × target vol ÷ asset vol. `--per-position` drops the ÷ N.
- **Leverage cap:** notional is capped at 1× its capital share by default (`--max-leverage`; 0 removes the cap, as futures need).
- **Portfolio target:** `--portfolio-vol` scales the whole book with 120-day correlations to hit a portfolio volatility.
- **Futures:** `--futures` converts notional to whole lots. Index lots are built in; stock lots come from the instrument master or `--lot SYMBOL=QTY`.

## Output
Lead with the sizes, then the volatility table and the estimated portfolio volatility. When one futures lot exceeds the volatility budget (common with ₹10-20 lakh accounts), say so plainly and suggest options or ETFs (NIFTYBEES, BANKBEES) instead. Re-size when volatility moves by 25% or more, not daily.
