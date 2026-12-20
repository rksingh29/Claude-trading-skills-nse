# Hypothesis card

- **Name:**
- **Market / universe:** (Nifty, Bank Nifty, Nifty 50 stocks, F&O stocks ...)
- **Condition (exact, testable):** e.g. `gap <= -1 and close > sma200`
- **Direction and holding period:** long/short, 1/5/10/20 sessions, entry at close or next open
- **Why it should work:** the behaviour or structural reason (forced selling, expiry hedging, FII flows, index rebalancing, results drift)
- **Who is on the other side:**
- **Expected effect size:** e.g. +0.3% over 5 days versus +0.1% baseline
- **Kill criteria, set before testing:** e.g. t vs baseline < 2, or negative in either half, or fewer than 30 events
- **Regime dependence to check:** above or below the 200-DMA, high or low VIX, pre or post Sep 2025 expiry change
- **Costs assumed:** bps round trip
- **Variations tried (count every one):**
- **Result and decision:**

## NSE structural breaks to respect
- **Weekly expiries:** the weekly expiry moved from Thursday to Tuesday from September 2025. Bank Nifty weeklies ended in November 2024.
- **Lot sizes:** revised in November 2024, December 2025 and January 2026.
- **STT:** raised in October 2024 and again from April 2026.
- **Exceptional periods:** treat the COVID crash (Mar 2020) and the election-result day (4 Jun 2024) as outliers. Test with and without them.
