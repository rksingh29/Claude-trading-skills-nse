# Porting map: tradermonty/claude-trading-skills → claude-trading-skills-nse

All 87 upstream skills (as of December 2026) and what happened to each. covered: 22, dropped: 21, merged: 10, ported: 31, replaced: 3.

- **ported**: rebuilt for NSE with the same purpose
- **merged / covered**: the job is done by another skill here
- **replaced**: an Indian equivalent instead of the US one
- **dropped**: US-only data, crypto, broker-specific, or meta tooling

| Upstream skill | Status | Here |
|---|---|---|
| backtest-expert | ported | nse-backtest-expert |
| breadth-chart-analyst | covered | nse-market-breadth (computes breadth instead of reading US breadth charts) |
| breakout-breadth-analyzer | covered | nse-market-breadth + nse-momentum-burst |
| breakout-trade-planner | ported | nse-breakout-planner |
| canslim-screener | ported | nse-canslim-screener |
| contrarian-setup-gate | covered | nse-exposure-coach caps and nse-ftd-detector |
| cot-contrarian-detector | replaced | nse-fii-dii-flows (participant-wise OI is India's closest equivalent to COT) |
| cross-sectional-edge-miner | covered | nse-edge-research (--universe event studies) |
| crypto-regime-analyzer | dropped | crypto; not NSE |
| data-quality-checker | covered | built into nse_core loaders (missing/stale candle notes) |
| dividend-growth-pullback-screener | ported | nse-dividend-screener --pullback |
| dividend-growth-ranker | ported | nse-dividend-screener (DPS CAGR, cuts) |
| downtrend-duration-analyzer | covered | nse-ftd-detector (correction length) and nse-edge-research |
| drawdown-circuit-breaker | ported | nse-drawdown-circuit-breaker |
| dual-axis-skill-reviewer | dropped | meta tool for reviewing skills, not trading |
| earnings-calendar | replaced | nse-earnings-reaction (results dates from NSE filings) + nse-economic-calendar --events |
| earnings-trade-analyzer | ported | nse-earnings-reaction |
| economic-calendar-fetcher | ported | nse-economic-calendar (India: RBI, CPI, GDP, Budget, expiries) |
| edge-candidate-agent | merged | nse-edge-research |
| edge-concept-synthesizer | merged | nse-edge-research |
| edge-hint-extractor | merged | nse-edge-research |
| edge-pipeline-orchestrator | merged | nse-edge-research (single event-study step) |
| edge-signal-aggregator | merged | nse-edge-research |
| edge-strategy-designer | merged | nse-edge-research + nse-backtest-expert |
| edge-strategy-reviewer | merged | nse-edge-research verdict rules |
| event-edge-miner | merged | nse-edge-research |
| exit-manager | ported | nse-exit-manager |
| exposure-coach | ported | nse-exposure-coach |
| failed-rally-screener | covered | nse-ftd-detector (failed rally attempts and failed FTDs) |
| finviz-screener | dropped | FINVIZ is US-only; NSE screens are in nse-screeners |
| ftd-detector | ported | nse-ftd-detector |
| futures-position-sizer | ported | nse-position-sizer future mode + nse-volatility-target-sizer --futures |
| fxmacrodata-calendar | dropped | paid FX macro data service; India macro is in nse-economic-calendar |
| ibd-distribution-day-monitor | covered | nse-ftd-detector distribution days (IBD data itself is US-only) |
| institutional-flow-tracker | ported | nse-fii-dii-flows |
| kanchi-dividend-review-monitor | dropped | US dividend SOP; partly covered by nse-dividend-screener |
| kanchi-dividend-sop | dropped | US dividend SOP |
| kanchi-dividend-us-tax-accounting | replaced | nse-fno-tax-helper (Indian tax) |
| macro-regime-detector | covered | nse-exposure-coach + nse-vix-regime (no free Indian cross-asset feed via Dhan) |
| manifoldbt-backtester | dropped | third-party US backtest engine |
| market-breadth-analyzer | ported | nse-market-breadth |
| market-environment-analysis | covered | nse-exposure-coach |
| market-news-analyst | dropped | needs a news feed; Claude's web search covers it ad hoc |
| market-top-detector | covered | nse-ftd-detector distribution days + nse-market-breadth divergence |
| mt5-robot-tester | dropped | MetaTrader 5; not used for NSE via Dhan |
| news-reaction-failure-analyzer | covered | nse-earnings-reaction (reaction-day low broken) and nse-edge-research |
| options-strategy-advisor | ported | nse-options-strategy-advisor |
| pair-trade-screener | ported | nse-pair-trade-screener |
| parabolic-short-trade-planner | dropped | shorting cash equity overnight isn't possible in India; F&O stock shorts can use nse-breakout-planner logic in reverse |
| pead-screener | ported | nse-earnings-reaction |
| portfolio-manager | dropped | depends on Alpaca broker; Dhan order and portfolio actions are out of scope (no order placement) |
| position-sizer | ported | nse-position-sizer |
| pre-trade-discipline-gate | covered | nse-drawdown-circuit-breaker + nse-exposure-coach |
| quant-method-selector | dropped | generic advice; no market-specific code |
| relative-strength-ranker | ported | nse-relative-strength |
| residual-edge-analyzer | merged | nse-edge-research |
| scenario-analyzer | ported | nse-scenario-analyzer (position stress grid with Indian event presets) |
| sector-analyst | ported | nse-sector-rotation |
| signal-postmortem | covered | nse-trade-journal postmortem + nse-weekly-digest |
| skill-designer | dropped | meta tool |
| skill-idea-miner | dropped | meta tool |
| skill-integration-tester | dropped | meta tool; this repo has pytest instead |
| stanley-druckenmiller-investment | dropped | US macro persona |
| stockbee-20pct-study | covered | nse-edge-research (e.g. --signal 'ret_5d >= 20') |
| stockbee-episodic-pivot-analyzer | ported | nse-momentum-burst gap screen |
| stockbee-exhaustion-hammer-screener | covered | nse-edge-research |
| stockbee-momentum-burst-screener | ported | nse-momentum-burst |
| stockbee-setup-fluency-trainer | dropped | training drill; not data-dependent |
| strategy-pivot-designer | dropped | meta workflow |
| strategy-portfolio-analyzer | covered | nse-volatility-target-sizer --portfolio-vol + nse-backtest-expert |
| strategy-research-journal | covered | nse-edge-research hypothesis card |
| technical-analyst | ported | nse-technical-analyst (adds CPR, pivots, Camarilla) |
| theme-detector | covered | nse-sector-rotation + industry clusters in nse-relative-strength and nse-momentum-burst |
| trade-hypothesis-ideator | merged | nse-edge-research |
| trade-performance-coach | ported | nse-weekly-digest |
| trader-memory-core | ported | nse-trade-journal |
| trading-skills-navigator | covered | README skill tables |
| trading-strategy-auditor | covered | nse-backtest-expert |
| uptrend-analyzer | ported | nse-uptrend-analyzer |
| us-market-bubble-detector | dropped | US-only |
| us-stock-analysis | dropped | US-only (FMP fundamentals) |
| us-undervalued-growth-screener | dropped | US-only; CAN SLIM with user fundamentals is the NSE path |
| value-dividend-screener | ported | nse-dividend-screener |
| vcp-intraday-entry | covered | nse-breakout-planner (buy-stop above pivot); intraday candles via Dhan if needed |
| vcp-screener | ported | nse-vcp-screener |
| volatility-target-sizer | ported | nse-volatility-target-sizer |
| weekly-performance-digest | ported | nse-weekly-digest |
