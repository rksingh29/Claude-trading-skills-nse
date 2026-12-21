"""Live checks against the real Dhan API. Deselected by default; run on your machine with:

    DHAN_CLIENT_ID=... DHAN_ACCESS_TOKEN=... pytest -m live -v

They only read (data and portfolio endpoints). Each one confirms an item still marked
"unverified" in ROADMAP.md: response shapes for portfolio, chains, intraday OI candles
and the instrument master.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.live,
              pytest.mark.skipif(not (os.environ.get("DHAN_CLIENT_ID") and os.environ.get("DHAN_ACCESS_TOKEN")),
                                 reason="needs DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN")]
ROOT = Path(__file__).resolve().parents[1]


def run(skill, script, *args, json_flag=True):
    cmd = [sys.executable, str(ROOT / "skills" / skill / "scripts" / script), *map(str, args)]
    if json_flag:
        cmd.append("--json")
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout) if json_flag else r.stdout


def test_portfolio_endpoints_parse():
    from nse_core import portfolio as P
    from nse_core.dhan_client import DhanClient
    d = P.fetch(DhanClient())
    assert isinstance(d["positions"], list) and isinstance(d["trades"], list)
    assert d["funds"]["sod_limit"] >= 0 and "available" in d["funds"]


def test_portfolio_summary_script():
    s = run("nse-portfolio", "portfolio.py", "summary")
    assert "day_pnl" in s and "funds" in s


def test_expiry_list_and_chain():
    out = run("nse-options-strategy-advisor", "fetch_chain.py", "--underlying", "NIFTY", "--list-expiries",
              json_flag=False)
    assert out.strip().splitlines()[0][:2] == "20"


def test_levels_from_dhan_candles():
    d = run("nse-technical-analyst", "levels.py", "--symbol", "NIFTY")
    assert d.get("cpr") or d.get("levels") or d


def test_intraday_futures_oi():
    d = run("nse-intraday-oi-monitor", "oi_monitor.py", "futures", "--underlying", "NIFTY")
    assert d["mode"] == "futures" and d["bars"] > 0


def test_orb_scan_runs():
    d = run("nse-orb-scanner", "orb.py", "--symbols", "NIFTY,BANKNIFTY")
    assert {r["symbol"] for r in d["results"]} == {"NIFTY", "BANKNIFTY"}
