# claude-trading-skills-nse

Claude skills for Indian F&O and equity traders: Nifty, Bank Nifty, FinNifty, Midcap Nifty and Sensex options and futures, plus NSE stocks. Data comes from the **Dhan** API. Indian charges (STT, exchange fees, GST, stamp duty, brokerage), lot sizes, expiry days and IST trading hours are built in.

Inspired by [tradermonty/claude-trading-skills](https://github.com/tradermonty/claude-trading-skills) (MIT), and rebuilt for Indian markets.

> These skills analyse, size and record. None of them places, changes or cancels orders. Not investment advice.

## Skills

### Plugin `nse-fno-core` (v0.1: F&O core)
| Skill | What it does |
|---|---|
| `nse-portfolio` | Read-only Dhan positions, holdings, funds and today's trades; writes the exit manager's positions file (keeping journal stops) and reconciles Dhan with the journal |
| `nse-position-sizer` | Lots or shares from a rupee risk budget, after charges, for option buying, option selling (with margin), futures, equity and Kelly sizing |
| `nse-options-strategy-advisor` | Live Dhan option chain → PCR, max pain, OI walls, ATM IV, expected move, skew; builds and compares spreads, straddles, strangles, iron condors and flies, or custom legs, with breakevens, PoP, greeks and charges |
| `nse-exit-manager` | EXIT / TRAIL / TIGHTEN / HOLD for open positions: premium stop, target, trailing stop, underlying invalidation level, 15:15 square-off, expiry-day cut-off, max hold time, theta drag |
| `nse-drawdown-circuit-breaker` | ALLOW / REDUCE / HALT for today from journal P&L: daily, weekly and monthly loss limits, losing streak, trades per day |
| `nse-trade-journal` | Logs each trade with its thesis, closes it with net P&L, R-multiple and MAE/MFE, and gives stats by setup, weekday or month, plus postmortems |
| `nse-backtest-expert` | Re-costs backtest or journal trades with Indian charges and slippage; reports PF, expectancy, drawdown, a bootstrap drawdown, 2x/3x slippage stress, results by weekday and expiry day, and NSE regime-break warnings |

### Plugin `nse-market-regime` (v0.2: market regime)
| Skill | What it does |
|---|---|
| `nse-market-breadth` | Advances/declines, % above 20/50/200-DMA, 52-week highs and lows, breadth thrust and divergence over the Nifty 500, the F&O list or any stock list |
| `nse-uptrend-analyzer` | 0-100 trend score and stage for Nifty, Bank Nifty, Fin Nifty, Midcap Select, Nifty 500 and 16 sector indices |
| `nse-ftd-detector` | Corrections, rally attempts, follow-through days, failures and distribution days, with volume from NIFTYBEES/BANKBEES |
| `nse-sector-rotation` | Sector RS vs Nifty over 1W-6M, RRG-style quadrants with a 4-week trail, risk-on vs defensive tone |
| `nse-vix-regime` | India VIX band, percentile and spikes, VIX vs realised vol, implied Nifty moves, ATM IV term structure, and a premium-selling call |
| `nse-fii-dii-flows` | FII/DII/Pro/Client positioning from NSE participant-wise OI files, and FII/DII cash flows |
| `nse-exposure-coach` | Combines all of the above (and the circuit breaker) into an exposure range and a size factor for nse-position-sizer |
| `nse-intraday-oi-monitor` | Long/short build-up, covering and unwinding on index futures from Dhan intraday OI, and strike-wise call/put writing from chain snapshots |

### Plugin `nse-screeners` (v0.3: swing screeners)
| Skill | What it does |
|---|---|
| `nse-relative-strength` | IBD-style 1-99 RS rating vs Nifty 500, 1-12 month relative returns, RS-line new highs, strongest industries |
| `nse-vcp-screener` | Minervini trend template + volatility contraction base: contraction sequence, pivot, stop, risk, near misses |
| `nse-momentum-burst` | 4% bursts on rising volume, gap-ups held above the prior high (episodic pivots), range expansions; price-band flags |
| `nse-breakout-planner` | Buy-stop entry, stop, 2R/3R targets, buy zone and share count after delivery charges, liquidity and position caps; reads VCP output |
| `nse-canslim-screener` | CAN SLIM letters from user-supplied quarterly EPS/sales (and optional shareholding), price and RS from candles |
| `nse-earnings-reaction` | Results-day gap and volume, 5/10/20-session drift, current PEAD candidates, drift stats by reaction size |

Screeners take `--universe nifty50`, `nifty100`, `nifty200`, `nifty500`, `niftynext50`, `midcap150`, `smallcap250`, `fno`, a CSV/symbols file, or a comma-separated mix. The default `nifty50,nifty500` scans the Nifty 500 and tags Nifty 50 members as N50. Named universes come from niftyindices.com constituent files, cached in `~/.nse-trading/universes/` and refreshed monthly.

### Plugin `nse-toolkit` (v1.0: everything else)
| Skill | What it does |
|---|---|
| `nse-fno-tax-helper` | F&O (non-speculative) and intraday (speculative) income, ICAI turnover, tax-audit and 44AA checks, loss set-off and carry-forward, new vs old regime tax, advance tax, ITR-3 and Income-tax Act 2025 notes |
| `nse-technical-analyst` | Chart-screenshot analysis framework, plus CPR, floor pivots, Camarilla, prior day/week/month levels and swing zones from candles |
| `nse-scenario-analyzer` | P&L grid for a book of options, futures and stocks across Nifty moves, IV shocks and days forward; Budget, RBI, election and crash presets |
| `nse-volatility-target-sizer` | Equal-volatility sizing for stocks and index futures, or a portfolio volatility target using correlations |
| `nse-pair-trade-screener` | Hedge ratio, ADF cointegration, half-life and z-score signals for NSE stock pairs, with lot-matched futures hedges |
| `nse-edge-research` | Hypothesis card plus a safe event-study engine: forward returns after a condition vs baseline, after costs, with stability checks |
| `nse-weekly-digest` | Weekly review from the journal with process checks (no stop, >1.2R losses, oversizing, overtrading, revenge trades) |
| `nse-economic-calendar` | RBI MPC, CPI, GDP, PMI, Budget, expiries and holidays, plus your own events, with expiry-clash flags |
| `nse-dividend-screener` | Yield, payout record, DPS growth and cuts from NSE corporate actions; upcoming ex-dates; dividend pullbacks |

### Plugin `nse-intraday` (v1.1: ORB, time machine, plan handoffs)
| Skill | What it does |
|---|---|
| `nse-orb-scanner` | Opening-range breakouts on Nifty and Bank Nifty futures and F&O stocks from Dhan 1/5-minute candles: forming, armed, triggered or expired, with volume and VWAP confirmation, retest mode, range-vs-ATR filter, entry cut-off, 2R target |
| `nse-intraday-time-machine` | Replays the rest of today 10,000 times from the instrument's own last 60 sessions of 5-minute bars: odds of target first, stop first or open at the 15:15 square-off, expected R, price fan; options repriced with Black-Scholes; ORB history replay |

**plan.json handoffs.** One trade plan passes from skill to skill, each adding its own section, in `~/.nse-trading/plan.json` (history in `~/.nse-trading/plans/`):
```bash
orb.py --symbols NIFTY --write-plan NIFTY            # or breakout planner: plan.py --symbol DIXON --capital 1000000 --write-plan DIXON
timemachine.py --write                               # + "timemachine": odds and verdict
size.py plan --capital 1000000 --risk-pct 0.5        # + "size": lots and quantity (uses risk_check's size factor)
check.py --capital 1000000 --plan                    # + "risk_check": PASS / REDUCE / BLOCK against today's loss budget
journal.py add --plan                                # logs the trade, + "journal_id"
check_exits.py --plan --live --update                # + "exit": HOLD / EXIT / TRAIL
```
Nothing in the chain places an order.

[PORTING.md](PORTING.md) maps all 87 upstream skills to what replaced them here, or why they were dropped.

Regime skills read daily candles from `--data-dir` CSVs, then a cache in `~/.nse-trading/cache/daily/`, then Dhan. Sector indices and India VIX are looked up by name in the Dhan instrument master (downloaded and refreshed automatically when older than 20 hours); pin any id in `~/.nse-trading/index_ids.json`. FII/DII data comes from NSE files the user downloads, because Dhan doesn't carry it.

## Setup
1. **Dhan credentials** (for live chains and quotes). Generate an access token on web.dhan.co (Profile → DhanHQ Trading APIs), then create `~/.nse-trading/dhan.env`:
   ```
   DHAN_CLIENT_ID=1000000001
   DHAN_ACCESS_TOKEN=eyJ...
   ```
   The token expires daily. Without credentials, skills accept chain or quote CSVs, or use the Dhan connector if one is in the Claude session.
2. Optional overrides in `~/.nse-trading/`:
   - `lot_sizes.json`: `{"NIFTY": 65, "BANKNIFTY": 30}`, for when NSE revises lot sizes
   - `charges.json`: `{"brokerage_per_order": 20}`, set to your plan
   - `holidays.txt`: one `YYYY-MM-DD` per line (NSE trading holidays), used to shift expiries
   - `NSE_RISK_FREE=0.06` environment variable: risk-free rate for greeks (set to the 91-day T-bill yield)

## Install
**Claude Code (plugin)**
```bash
claude plugin marketplace add <your-github-user>/claude-trading-skills-nse   # or a local path to this folder
claude plugin install nse-fno-core@claude-trading-skills-nse
claude plugin install nse-market-regime@claude-trading-skills-nse
claude plugin install nse-screeners@claude-trading-skills-nse
claude plugin install nse-toolkit@claude-trading-skills-nse
claude plugin install nse-intraday@claude-trading-skills-nse
```
**Claude app**: upload each `dist/<skill>.skill` file in Customize → Skills. For live Dhan data in the app, also allow `api.dhan.co` (plus `images.dhan.co` for the instrument master and `www.niftyindices.com` for index constituents) in the app's network allowlist under Settings → Capabilities. Otherwise use the Dhan connector or CSVs.

## Use as a library
This repo installs as a Python package (`nse_core` plus every skill folder), so other projects can depend on it instead of copying it:
```bash
pip install "claude-trading-skills-nse @ git+https://github.com/rksingh29/claude-trading-skills-nse"
python -c "from nse_core.skills_path import skills_dir; print(skills_dir())"
```
The MCP server that exposes these skills and the daily routine to Claude Desktop lives in its own repo and depends on this one.

Live checks on your machine: `DHAN_CLIENT_ID=... DHAN_ACCESS_TOKEN=... pytest -m live -v` (deselected by default).

## Develop
```
core/nse_core/        shared library: Dhan client, contracts and expiries, charges, greeks, journal, io,
                      indicators, market (index ids, universes, cached candles), participants (NSE reports), screen (universes, RS rating, trend template),
                      plan (plan.json handoffs), intraday (session bars, opening range, VWAP, front-month futures)
skills/<name>/        SKILL.md + scripts/ (+ a vendored copy of nse_core) + references/
tests/                pytest, with fixtures in Dhan's response format
scripts/build.py      sync core into skills → dist/*.skill → plugins/ + .claude-plugin/marketplace.json
```
```bash
python3 -m pytest -q tests          # offline; add -m live for Dhan checks
python3 scripts/build.py
```
Edit only `core/nse_core`. The copies inside each skill are regenerated by `build.py`.

### Reference data and as-of dates
| Item | Value | As of |
|---|---|---|
| Lot sizes | NIFTY 65, BANKNIFTY 30, FINNIFTY 60, MIDCPNIFTY 120, SENSEX 20 | Jan 2026 (NSE/FAOP/70616) |
| Expiries | Nifty weekly Tuesday; other NSE indices monthly, last Tuesday; Sensex weekly Thursday | Sep 2025 onward |
| STT | Options 0.15% of sell premium (and of intrinsic value on exercise); futures 0.05% sell side | 1 Apr 2026 |
| Stamp duty | Options 0.003%, futures 0.002% (buy side) | — |
| SEBI fee | Rs 10 per crore | — |
| GST | 18% on brokerage, exchange charges and SEBI fee | — |
| Dhan endpoints | `/charts/historical`, `/charts/intraday`, `/charts/rollingoption`, `/optionchain`, `/optionchain/expirylist`, `/marketfeed/ltp` | dhanhq SDK 2.3.0 |

See [ROADMAP.md](ROADMAP.md) for the next phases.

## License
MIT. See LICENSE.
