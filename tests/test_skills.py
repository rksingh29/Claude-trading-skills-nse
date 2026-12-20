"""End-to-end smoke tests: run each skill's script the way Claude would."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"


def run(skill, script, *args, env=None):
    cmd = [sys.executable, "-I", str(ROOT / "skills" / skill / "scripts" / script), *map(str, args)]
    import os
    e = {**os.environ, **(env or {})}
    r = subprocess.run(cmd, capture_output=True, text=True, env=e)
    assert r.returncode == 0, r.stderr
    return r.stdout


@pytest.fixture(scope="module")
def chain_csv(tmp_path_factory):
    sys.path.insert(0, str(ROOT / "core"))
    from nse_core import io
    from nse_core.dhan_client import chain_to_rows
    p = tmp_path_factory.mktemp("c") / "nifty.csv"
    io.save_chain(p, chain_to_rows(json.loads((FIX / "dhan_chain.json").read_text()), "2026-12-22"))
    return p


# ---- position sizer
def test_sizer_option_buy():
    d = json.loads(run("nse-position-sizer", "size.py", "option-buy", "--underlying", "NIFTY", "--entry", 120,
                       "--stop", 85, "--capital", 500000, "--json"))
    assert d["lot_size"] == 65 and d["recommended_lots"] == 2 and d["max_loss_at_stop_rs"] <= 5000


def test_sizer_zero_lots_warns():
    d = json.loads(run("nse-position-sizer", "size.py", "option-buy", "--underlying", "BANKNIFTY", "--entry", 400,
                       "--stop", 200, "--capital", 100000, "--json"))
    assert d["recommended_lots"] == 0 and "warning" in d


def test_sizer_future_short():
    d = json.loads(run("nse-position-sizer", "size.py", "future", "--underlying", "NIFTY", "--side", "short",
                       "--entry", 26000, "--stop", 26100, "--capital", 1000000, "--json"))
    assert d["recommended_lots"] == 1  # 100 pts x 65 = 6500 + costs <= 10000


def test_sizer_stock_needs_lot():
    r = subprocess.run([sys.executable, str(ROOT / "skills/nse-position-sizer/scripts/size.py"), "option-buy",
                        "--underlying", "RELIANCE", "--entry", "20", "--stop", "10", "--capital", "100000"],
                       capture_output=True, text=True)
    assert r.returncode != 0 and "lot-size" in r.stderr


# ---- options advisor
def test_chain_stats(chain_csv):
    d = json.loads(run("nse-options-strategy-advisor", "chain_stats.py", "--chain", chain_csv, "--json"))
    assert d["atm"] == 26000 and d["strike_step"] == 50 and d["call_oi_walls"][0]["strike"] == 26200
    assert d["put_oi_walls"][0]["strike"] == 25800


def test_iron_condor_defined_risk(chain_csv):
    d = json.loads(run("nse-options-strategy-advisor", "strategy.py", "--chain", chain_csv,
                       "--strategy", "iron_condor", "--short-offset", 3, "--wing", 2, "--json"))
    assert d["credit_or_debit"] == "credit" and len(d["breakevens"]) == 2
    width = 100 * 65
    assert d["max_profit_rs"] == pytest.approx(d["net_premium_rs"], abs=1)
    assert -d["max_loss_rs"] == pytest.approx(width - d["net_premium_rs"], abs=1)
    assert 0 < d["pop_pct"] < 100


def test_short_strangle_unlimited(chain_csv):
    d = json.loads(run("nse-options-strategy-advisor", "strategy.py", "--chain", chain_csv,
                       "--strategy", "short_strangle", "--json"))
    assert d["max_loss_rs"] == "unlimited" and d["warnings"]


def test_custom_legs_bull_call(chain_csv):
    d = json.loads(run("nse-options-strategy-advisor", "strategy.py", "--chain", chain_csv,
                       "--legs", "BUY CE 26000, SELL CE 26200", "--lots", 2, "--json"))
    assert d["credit_or_debit"] == "debit" and d["lots"] == 2
    assert d["max_profit_rs"] == pytest.approx(200 * 130 + d["net_premium_rs"], abs=1)


# ---- journal + circuit breaker + backtest
def test_journal_flow_and_breaker(tmp_path):
    j = tmp_path / "j.csv"
    env = {"NSE_JOURNAL": str(j)}
    ids = []
    for entry, exit_ in [(120, 80), (100, 70), (90, 60)]:
        out = json.loads(run("nse-trade-journal", "journal.py", "add", "--underlying", "NIFTY", "--lots", 1,
                             "--entry", entry, "--stop", entry - 40, "--at", "2026-12-21T10:00", env=env))
        ids.append((out["added"], exit_))
    for tid, ex in ids:
        run("nse-trade-journal", "journal.py", "close", "--id", tid, "--exit", ex, "--reason", "stop",
            "--at", "2026-12-21T11:00", env=env)
    st = json.loads(run("nse-trade-journal", "journal.py", "stats", "--by", "setup", env=env))
    assert st["overall"]["trades"] == 3 and st["overall"]["win_rate_pct"] == 0
    d = json.loads(run("nse-drawdown-circuit-breaker", "check.py", "--capital", 500000, "--date", "2026-12-21",
                       "--json", env=env))
    assert d["decision"] == "HALT" and d["losing_streak_today"] == 3
    d2 = json.loads(run("nse-drawdown-circuit-breaker", "check.py", "--capital", 500000, "--date", "2026-12-22",
                        "--json", env=env))
    assert d2["decision"] in ("ALLOW", "REDUCE")
    bt = json.loads(run("nse-backtest-expert", "evaluate.py", "--journal", "--json", env=env))
    assert bt["base"]["trades"] == 3 and any("Only 3 trades" in v for v in bt["verdict"])


def test_backtest_csv_regime_and_stress(tmp_path):
    import random
    rnd = random.Random(1)
    rows = ["entry_time,exit_time,side,entry,exit,lots"]
    for i in range(120):
        m, d = (8 + i // 25), 1 + (i % 25)
        e = 100 + rnd.uniform(-20, 20)
        x = e + rnd.choice([18, 22, -10, -12, 25, -11])
        rows.append(f"2025-{m:02d}-{d:02d}T10:{i % 60:02d},2025-{m:02d}-{d:02d}T13:00,long,{e:.2f},{x:.2f},1")
    p = tmp_path / "t.csv"; p.write_text("\n".join(rows))
    d = json.loads(run("nse-backtest-expert", "evaluate.py", "--trades", p, "--capital", 500000, "--json"))
    assert d["base"]["trades"] == 120 and d["cost_drag_rs"] > 0
    assert d["stress"]["slippage_x3"]["net_pnl_rs"] < d["base"]["net_pnl_rs"]
    assert any("Thursday to Tuesday" in r for r in d["regime_breaks_in_period"])


# ---- exit manager
def test_exit_rules(tmp_path):
    pos = [
        {"id": "a", "contract": "NIFTY 26000 CE", "side": "long", "qty": 65, "entry": 120, "stop": 85, "target": 190,
         "entry_time": "2026-12-22T09:40", "expiry": "2026-12-22"},
        {"id": "b", "contract": "NIFTY 26100 CE", "side": "long", "qty": 65, "entry": 100, "stop": 70,
         "trail_pct": 20, "trail_after_pct": 30, "high_water": 100, "entry_time": "2026-12-22T09:40"},
        {"id": "c", "contract": "NIFTY 25900 PE", "side": "short", "qty": 65, "entry": 80, "stop": 140,
         "target": 30, "entry_time": "2026-12-22T09:40", "spot_invalidation": {"below": 25950}},
        {"id": "d", "contract": "NIFTY 26050 CE", "side": "long", "qty": 65, "entry": 90, "stop": 60,
         "entry_time": "2026-12-22T09:40", "expiry": "2026-12-22"},
    ]
    pp = tmp_path / "p.json"; pp.write_text(json.dumps(pos))
    q = tmp_path / "q.json"; q.write_text(json.dumps({"a": 84, "b": 140, "c": 60, "d": 95, "SPOT": 25940}))
    r = {x["id"]: x for x in json.loads(run("nse-exit-manager", "check_exits.py", "--positions", pp, "--quotes", q,
                                             "--now", "2026-12-22T11:00", "--json", "--update"))}
    assert r["a"]["action"] == "EXIT" and "stop" in r["a"]["reason"]
    assert r["b"]["action"] == "TRAIL" and r["b"]["new_stop"] == 112.0
    assert r["c"]["action"] == "EXIT" and "thesis" in r["c"]["reason"]
    assert r["d"]["action"] == "HOLD"
    saved = {x["id"]: x for x in json.loads(pp.read_text())}
    assert saved["b"]["stop"] == 112.0 and saved["b"]["high_water"] == 140
    late = {x["id"]: x for x in json.loads(run("nse-exit-manager", "check_exits.py", "--positions", pp, "--quotes", q,
                                                "--now", "2026-12-22T14:45", "--json"))}
    assert late["d"]["action"] == "EXIT" and "expiry day" in late["d"]["reason"]
