# Roadmap

Each phase ships as `.skill` files plus a Claude Code plugin, built on `core/nse_core`.

## Phase 1: F&O core (v0.1, done)
nse-position-sizer, nse-options-strategy-advisor, nse-exit-manager, nse-drawdown-circuit-breaker, nse-trade-journal, nse-backtest-expert.

## Phase 2: market regime (plugin `nse-market-regime`, v0.2, done)
| New skill | Idea from the original | NSE version |
|---|---|---|
| nse-market-breadth | market-breadth-analyzer | Nifty 500 advance/decline, % above 20/50/200 DMA, new highs and lows, from Dhan daily candles |
| nse-uptrend-analyzer | uptrend-analyzer | Trend scoring for Nifty, Bank Nifty and sectoral indices |
| nse-ftd-detector | ftd-detector | Follow-through days on Nifty 50 and Nifty 500 |
| nse-sector-rotation | sector-analyst, theme-detector | Relative strength of Nifty sector indices (Bank, IT, Auto, Pharma, FMCG, Metal, Realty, PSU Bank, Energy) |
| nse-vix-regime | (new) | India VIX level and percentile, and the ATM IV term structure from Dhan chains |
| nse-fii-dii-flows | institutional-flow-tracker | FII/DII cash and F&O participant OI, from NSE reports the user supplies |
| nse-exposure-coach | exposure-coach | Combines regime signals into a suggested exposure and size factor |
| nse-intraday-oi-monitor | (new) | Intraday OI build-up (long buildup, short covering, and so on) on index futures and options |

## Phase 3: swing screeners (plugin `nse-screeners`, v0.3, done)
| New skill | Idea from the original | NSE version |
|---|---|---|
| nse-vcp-screener | vcp-screener | Minervini VCP on Nifty 50, Nifty 500, the F&O list or any list |
| nse-canslim-screener | canslim-screener | CAN SLIM using quarterly results the user supplies (Dhan has no fundamentals) |
| nse-relative-strength | relative-strength-ranker | RS vs Nifty 500 over 3, 6 and 12 months |
| nse-momentum-burst | stockbee momentum/episodic-pivot | 4% breakout and gap screens on F&O stocks |
| nse-breakout-planner | breakout-trade-planner | Entry, stop and size plan, feeding nse-position-sizer |
| nse-earnings-reaction | earnings-trade-analyzer, pead-screener | Post-results drift on NSE results days |

## Phase 4: everything else worth porting (plugin `nse-toolkit`, v1.0, done)
See PORTING.md for the skill-by-skill map. Built: nse-fno-tax-helper, nse-technical-analyst, nse-scenario-analyzer, nse-volatility-target-sizer, nse-pair-trade-screener, nse-edge-research (ideator + edge pipeline), nse-weekly-digest (with signal-postmortem checks), nse-economic-calendar, nse-dividend-screener.

- **Port**: technical-analyst (chart screenshots), scenario-analyzer, trade-hypothesis-ideator, signal-postmortem, weekly-performance-digest, volatility-target-sizer, pair-trade-screener (NSE pairs), economic-calendar (RBI, CPI, GDP, Budget), edge-* research pipeline (simplified).
- **Replace**: US tax skills with an Indian F&O tax helper (business income, turnover for audit, ITR-3 notes); dividend skills with NSE dividend screeners.
- **Drop**: US-only data skills (FINVIZ, IBD distribution days, US bubble detector, COT, MT5, crypto), unless asked for.

## Data notes
- Dhan has no fundamentals and no market-breadth endpoint. Breadth is computed from candles over a universe list. Fundamentals come from user-supplied files or another connector.
- The instrument master (`api-scrip-master.csv`) changes daily for F&O. `market.ensure_master` re-downloads it when older than 20 hours and falls back to the cached copy.
- Dhan index candles carry no volume. Volume-based checks (FTD, distribution days) use index ETFs such as NIFTYBEES.

## Phase 5: intraday ORB, time machine and plan handoffs (plugin `nse-intraday`, v1.1, done)
Ideas borrowed from [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) (MIT), rebuilt for NSE F&O on Dhan, still with no order placement.
| New piece | Idea from | NSE version |
|---|---|---|
| nse-orb-scanner | trader-scanner, trader-entry | Opening-range breakouts on Nifty and Bank Nifty futures and F&O stocks from Dhan 1/5-minute candles, with an entry timer (no entries after a cut-off, re-test and volume confirmation) |
| nse-intraday-time-machine | trader-timemachine | Monte Carlo of the rest of today for one futures, stock or option plan by resampling the instrument's own 5-minute bars from the last 60 sessions; odds of target first, stop first, or square-off at 15:15, plus a history replay of the same ORB rule |
| plan.json handoffs | trader/plan.json | `nse_core.plan`: one plan file passed scan → time machine → size → risk check → journal → exit manager, each skill adding its section |

Wired into plan.json: nse-breakout-planner (`--write-plan`), nse-position-sizer (`size.py plan`), nse-drawdown-circuit-breaker (`--plan`), nse-trade-journal (`add --plan`), nse-exit-manager (`--plan`).
Not borrowed (yet): price and IST-clock alerts, news monitor, bulk/block-deal tracker.

## Phase 6: MCP server and read-only portfolio (v1.2)
- `nse-mcp`: every skill as an MCP tool (`uvx --from git+... nse-mcp`), Dhan credentials from the client's env block, `generated_at` / `data_delay` on every result, reports named `YYYY-MM-DD_HHmm_<tool>.json`.
- Workflow tools for the daily routine: `morning_routine`, `scan_and_plan`, `log_trade`, `check_trade`, `end_of_day`, `weekly_review`, `monthly_review`, plus matching prompts.
- `nse-portfolio`: read-only Dhan positions, holdings, fund limits and trades, feeding the exit manager, the journal (reconcile) and so the circuit breaker.
- Read-only by construction: the Dhan client calls only an allowlist of data and portfolio endpoints.
- `pytest -m live` checks against Dhan (deselected by default).

Next: portfolio action report with net greeks per underlying, a roll finder for short options, and unusual options activity (MAD z-score on chain snapshots) in nse-intraday-oi-monitor.

## After v1.1
- First live run of the intraday pieces: Dhan intraday candles for index futures (`oi` flag), the 90-day request cap, and front-month resolution near expiry.
- First live run against Dhan (chains, candles, intraday OI, instrument master) and fixes from it.
- Add FY 2027-28 RBI dates and update tax rules after Budget 2027 (the monthly reference-data check covers this).
