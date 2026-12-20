---
name: nse-exposure-coach
description: Combine NSE regime readings (trend, breadth, follow-through day status, India VIX, FII/DII flows, sector rotation and the drawdown circuit breaker) into one suggested market exposure range and a position-size factor for nse-position-sizer, adjusted for swing, intraday, option-selling or option-buying styles. Use when the user asks how much to deploy, whether to be aggressive or defensive, or for a daily or weekly market regime summary.
---

# NSE Exposure Coach

## Step 1: gather the readings
Run whichever of these the user's data allows, each with `--json` (each is its own skill; their scripts live in those skill folders):
```bash
trend.py --json > trend.json            # nse-uptrend-analyzer   (weight 30%)
breadth.py --universe ... --json > breadth.json   # nse-market-breadth (25%)
ftd.py --json > ftd.json                # nse-ftd-detector       (15%)
vix.py --json > vix.json                # nse-vix-regime         (15%)
flows.py ... --json > flows.json        # nse-fii-dii-flows      (10%)
sectors.py --json > sectors.json        # nse-sector-rotation    (5%)
check.py --capital ... --json > circuit.json   # nse-drawdown-circuit-breaker (override)
```
Missing inputs are fine: their weight is spread over the rest, and the output lists what was missing.

## Step 2: combine
```bash
python3 scripts/exposure.py --trend trend.json --breadth breadth.json --ftd ftd.json --vix vix.json \
    --flows flows.json --sectors sectors.json --circuit circuit.json --style option-selling
```
`--style`: swing (default), intraday, option-selling, option-buying.

## Rules
| Score | Exposure | Size factor | Stance |
|---|---|---|---|
| 70+ | 80-100% | x1.0 | Offensive |
| 55-70 | 60-80% | x0.75 | Constructive |
| 40-55 | 40-60% | x0.5 | Neutral |
| 25-40 | 20-40% | x0.25 | Defensive |
| <25 | 0-20% | x0 | Capital preservation |

Caps: correction without an FTD → 40; 5+ distribution days → 60; Nifty trend under 40 → 50; VIX spike → 40. A circuit-breaker HALT sets size to 0, and REDUCE multiplies it.
Style: option selling multiplies by the VIX call (favourable 1, neutral 0.75, caution 0.5, avoid 0). Option buying halves size when VIX is at the 80th percentile or higher.

## Output
Lead with the exposure range and size factor in one line, then the stance and bias, any caps and stale inputs, sector focus, and the input table. Tell the user how to apply it: multiply their usual `--risk-pct` in nse-position-sizer by the size factor. This is a discipline aid, not a forecast. The user decides.
