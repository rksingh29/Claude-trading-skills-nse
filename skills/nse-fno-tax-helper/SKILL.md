---
name: nse-fno-tax-helper
description: Estimate Indian income tax on trading results - F&O as non-speculative business income, intraday as speculative, delivery as STCG/LTCG - with ICAI turnover, tax-audit and books-of-account checks, loss set-off and carry-forward, new vs old regime tax, advance-tax instalments and ITR-3 filing notes, from the trade journal or a broker P&L file. Use when the user asks about tax on F&O or intraday trading, F&O turnover, whether they need a tax audit, how to set off F&O losses, advance tax, or which ITR to file.
---

# NSE F&O Tax Helper

A planning estimate and a checklist to discuss with a chartered accountant. It is not tax advice and doesn't file anything. Read `references/fno_tax_india.md` for the rules and their as-of dates before answering detailed questions.

## Inputs
- **The trade journal** (nse-trade-journal), the default. Option and future trades are F&O, `equity_intraday` is speculative, and `equity` is capital gains by holding period.
- **Or a broker P&L file** (for example Dhan's Tax P&L report from web.dhan.co → Reports) reshaped to `date,category,pnl,charges` with category `fno`, `intraday`, `stcg` or `ltcg`. Map the broker's segments carefully and show the user the mapping.
- Ask for: salary, other income (interest, rent), trading expenses (data, software, internet), brought-forward losses, TDS already deducted, and whether they ever opted for presumptive tax (44AD) in the last five years.

## Run
```bash
python3 scripts/tax.py --fy 2025-26
python3 scripts/tax.py --fy 2026-27 --pnl dhan_pnl.csv --salary 1800000 --expenses 36000 --tds 210000
python3 scripts/tax.py --fy 2025-26 --stcg 150000 --ltcg 210000 --bf-fno-loss 80000 --prior-44ad --json
```
`--regime both` (the default) compares the new and old regimes. `--rules my_rules.json` overrides any value in `scripts/tax_rules.py`.

## What it computes
- Net F&O and intraday results after charges (STT included, since it is deductible against business income) and expenses.
- Turnover by the ICAI method (sum of absolute trade P&L) and the audit decision: over Rs 10 crore, or the 44AB(e) case where profit is under 6% after an earlier 44AD opt-in.
- Set-off: F&O loss against other non-salary income and capital gains; intraday loss only against speculative profit. Carry-forward of 8 and 4 years.
- Tax under each regime with the 87A rebate (not on 111A/112A gains), surcharge (capped at 15% on equity gains), cess, and advance-tax instalments.
- Filing form and due dates for the year, under the 1961 Act for FY 2025-26 and the Income-tax Act 2025 (tax year) from FY 2026-27.

## Output
Lead with three lines: net F&O and intraday result, turnover and whether an audit is needed, and estimated tax under the cheaper regime. Then the tables and set-off notes. Always say:
- Surcharge marginal relief and 234B/C interest are not computed.
- Section numbers under the 2025 Act are as reported and should be checked against the notified Act and forms.
- A loss can only be carried forward if the return is filed by the due date.
