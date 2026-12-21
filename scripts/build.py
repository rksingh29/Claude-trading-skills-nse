#!/usr/bin/env python3
"""Sync core into skills, then build .skill packages and the Claude Code plugin.

  python3 scripts/build.py            # sync + dist/*.skill + plugins/
  python3 scripts/build.py --sync     # only copy core/nse_core into each skill
"""
from __future__ import annotations

import argparse
import json
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "core" / "nse_core"
SKILLS = ROOT / "skills"
DIST = ROOT / "dist"
VERSION = (ROOT / "VERSION").read_text().strip()

# plugin name -> (description, skills)
PLUGINS = {
    "nse-fno-core": ("NSE F&O core: position sizing, option strategies on live Dhan chains, exits, "
                     "drawdown circuit breaker, trade journal, backtest review and a read-only Dhan portfolio reader.",
                     ["nse-portfolio", "nse-position-sizer", "nse-options-strategy-advisor", "nse-exit-manager",
                      "nse-drawdown-circuit-breaker", "nse-trade-journal", "nse-backtest-expert"]),
    "nse-market-regime": ("NSE market regime: breadth, index and sector trend, follow-through days, sector rotation, "
                          "India VIX and IV term structure, FII/DII positioning, intraday OI build-up, and an "
                          "exposure coach that combines them.",
                          ["nse-market-breadth", "nse-uptrend-analyzer", "nse-ftd-detector", "nse-sector-rotation",
                           "nse-vix-regime", "nse-fii-dii-flows", "nse-exposure-coach", "nse-intraday-oi-monitor"]),
    "nse-screeners": ("NSE swing screeners on Nifty 50, Nifty 500, F&O stocks or any list: relative strength, "
                      "Minervini VCP, momentum bursts and gaps, CAN SLIM, post-results drift, and a breakout "
                      "trade planner.",
                      ["nse-relative-strength", "nse-vcp-screener", "nse-momentum-burst", "nse-breakout-planner",
                       "nse-canslim-screener", "nse-earnings-reaction"]),
    "nse-toolkit": ("NSE trader toolkit: Indian F&O tax helper, technical levels (CPR, pivots), scenario stress tests, "
                    "volatility-target sizing, pair trades, edge research, weekly digest, India economic calendar and "
                    "dividend screener.",
                    ["nse-fno-tax-helper", "nse-technical-analyst", "nse-scenario-analyzer", "nse-volatility-target-sizer",
                     "nse-pair-trade-screener", "nse-edge-research", "nse-weekly-digest", "nse-economic-calendar",
                     "nse-dividend-screener"]),
    "nse-intraday": ("NSE intraday: opening-range breakout scanner and entry timer for Nifty, Bank Nifty and F&O "
                     "stocks, and a time machine that replays the rest of the day to give target-first, stop-first "
                     "and square-off odds for a plan. Plans hand off to the sizer, circuit breaker, journal and "
                     "exit manager through plan.json. Never places orders.",
                     ["nse-orb-scanner", "nse-intraday-time-machine", "nse-order-flow"]),
}

IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", "tests")


def sync():
    for s in sorted(p for p in SKILLS.iterdir() if (p / "SKILL.md").exists()):
        dst = s / "scripts" / "nse_core"
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(CORE, dst, ignore=IGNORE)
    print("synced nse_core into", len(list(SKILLS.glob("*/SKILL.md"))), "skills")


def build_skills():
    DIST.mkdir(exist_ok=True)
    for old in DIST.glob("*.skill"):
        old.unlink()
    for s in sorted(p for p in SKILLS.iterdir() if (p / "SKILL.md").exists()):
        out = DIST / f"{s.name}.skill"
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(s.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                    z.write(f, f"{s.name}/{f.relative_to(s)}")
        print("built", out.relative_to(ROOT))


def build_plugins():
    pdir = ROOT / "plugins"
    if pdir.exists():
        shutil.rmtree(pdir)
    entries = []
    for name, (desc, skills) in PLUGINS.items():
        root = pdir / name
        (root / ".claude-plugin").mkdir(parents=True)
        (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({
            "name": name, "version": VERSION, "description": desc,
            "author": {"name": "claude-trading-skills-nse"}, "license": "MIT",
            "keywords": ["nse", "nifty", "options", "fno", "dhan", "trading", "india"]}, indent=2))
        for s in skills:
            shutil.copytree(SKILLS / s, root / "skills" / s, ignore=IGNORE)
        entries.append({"name": name, "source": f"./plugins/{name}", "description": desc,
                        "version": VERSION, "category": "productivity"})
        print("built plugin", name, "with", len(skills), "skills")
    (ROOT / ".claude-plugin").mkdir(exist_ok=True)
    (ROOT / ".claude-plugin" / "marketplace.json").write_text(json.dumps({
        "name": "claude-trading-skills-nse",
        "owner": {"name": "claude-trading-skills-nse"},
        "description": "Claude skills for Indian (NSE/BSE) F&O and equity traders, with Dhan data.",
        "plugins": entries}, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sync", action="store_true")
    a = ap.parse_args()
    sync()
    if not a.sync:
        build_skills()
        build_plugins()
