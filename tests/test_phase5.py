"""Phase 5 tests: ORB scanner, intraday time machine, plan.json handoffs."""
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

import synth
from nse_core import plan as PL

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 18)


def j(skill, script, *args, env=None, json_flag=True):
    cmd = [sys.executable, "-I", str(ROOT / "skills" / skill / "scripts" / script), *map(str, args)]
    if json_flag:
        cmd.append("--json")
    r = subprocess.run(cmd, capture_output=True, text=True,
                       env={"HOME": "/nonexistent-home", "PATH": "/usr/bin:/bin", **(env or {})})
    assert r.returncode == 0, r.stderr + r.stdout
    return json.loads(r.stdout)


def orb_today(until="15:25", breakout=True):
    """Today's NIFTY bars: 15-minute range 26000-26060, long break at 09:35 on volume, then a run to 26300."""
    bars, t = [], 0
    path = [(26010, 26060, 26000, 26030, 1000), (26030, 26055, 26005, 26020, 1000), (26020, 26050, 26002, 26040, 1000),
            (26040, 26058, 26020, 26045, 900)]
    if breakout:
        path += [(26045, 26095, 26040, 26090, 3000)] + [(26090 + 10 * i, 26105 + 10 * i, 26085 + 10 * i, 26100 + 10 * i, 1200)
                                                         for i in range(22)]
    else:
        path += [(26040, 26055, 26010, 26030, 800)] * 23
    while len(path) < 75:
        c = path[-1][3]
        path.append((c, c + 5, c - 5, c, 800))
    from datetime import datetime, timedelta
    t0 = datetime(DAY.year, DAY.month, DAY.day, 9, 15)
    for i, (o, h, l, c, v) in enumerate(path):
        t = t0 + timedelta(minutes=5 * i)
        if t.strftime("%H:%M") > until:
            break
        bars.append((t.isoformat(), o, h, l, c, v))
    return bars


@pytest.fixture
def bars_dir(tmp_path):
    past = synth.trading_days(date(2026, 12, 17), 30)
    hist = synth.intraday_sessions(past, start=25800, seed=7)
    synth.write_intraday(tmp_path, "NIFTY", hist + orb_today())
    return tmp_path


def test_plan_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("NSE_TRADING_HOME", str(tmp_path))
    p = PL.new("nifty", "future", "long", 100, 95, 110, created_by="test")
    out = PL.save(p)
    assert out.exists() and PL.latest_path().exists()
    q = PL.load()
    assert q["symbol"] == "NIFTY" and q["id"] == p["id"]
    assert PL.r_multiple(q, 105) == 1.0
    with pytest.raises(ValueError):
        PL.new("NIFTY", "future", "long", 100, 101)
    with pytest.raises(ValueError):
        PL.new("NIFTY", "option", "long", 100, 90)


def test_intraday_helpers():
    from nse_core import intraday as D
    rows = [{"datetime": b[0], "open": b[1], "high": b[2], "low": b[3], "close": b[4], "volume": b[5]} for b in orb_today()]
    s = D.bars_by_session(rows)[DAY.isoformat()]
    o = D.opening_range(s, 15)
    assert (o["high"], o["low"], o["bars"], o["complete"]) == (26060, 26000, 3, True)
    r15 = D.resample(s, 15)
    assert len(r15) == 25 and r15[0]["high"] == 26060 and r15[0]["volume"] == 3000


def test_orb_triggered(bars_dir):
    d = j("nse-orb-scanner", "orb.py", "--symbols", "NIFTY", "--csv-dir", bars_dir, "--date", DAY)
    r = d["results"][0]
    assert r["state"] == "TRIGGERED", r
    assert (r["side"], r["trigger_time"], r["entry"], r["stop"]) == ("long", "09:35", 26090, 26000)
    assert r["target"] == 26270 and r["result_so_far"].startswith("target hit")
    assert r["kind"] == "future" and r["lot_size"] == 65


def test_orb_armed_and_low_volume(tmp_path):
    past = synth.trading_days(date(2026, 12, 17), 20)
    synth.write_intraday(tmp_path, "NIFTY", synth.intraday_sessions(past, start=25800, seed=7) + orb_today(until="09:55"))
    r = j("nse-orb-scanner", "orb.py", "--symbols", "NIFTY", "--csv-dir", tmp_path, "--date", DAY, "--volx", "5")["results"][0]
    assert r["state"] == "ARMED" and r["long_trigger"] == pytest.approx(26073.03, abs=0.01)
    assert any("low volume" in f for f in r["flags"])


def test_orb_expired_and_skip(tmp_path):
    past = synth.trading_days(date(2026, 12, 17), 20)
    synth.write_intraday(tmp_path, "NIFTY", synth.intraday_sessions(past, start=25800, seed=7) + orb_today(breakout=False))
    r = j("nse-orb-scanner", "orb.py", "--symbols", "NIFTY", "--csv-dir", tmp_path, "--date", DAY)["results"][0]
    assert r["state"] == "EXPIRED"
    r = j("nse-orb-scanner", "orb.py", "--symbols", "NIFTY", "--csv-dir", tmp_path, "--date", DAY,
          "--max-or-atr", "0.01")["results"][0]
    assert r["state"] == "SKIP"


def test_timemachine_odds(bars_dir):
    base = ["--symbol", "NIFTY", "--instrument", "future", "--side", "long", "--csv-dir", bars_dir, "--date", DAY,
            "--now", "10:00", "--price", "26000", "--entered", "--replays", "2000"]
    near = j("nse-intraday-time-machine", "timemachine.py", *base, "--entry", "26000", "--stop", "25700", "--target", "26050")
    far = j("nse-intraday-time-machine", "timemachine.py", *base, "--entry", "26000", "--stop", "25950", "--target", "26300")
    for d in (near, far):
        m = d["mc"]
        assert m["p_target"] + m["p_stop"] + m["p_squareoff"] + m["p_not_triggered"] == pytest.approx(100, abs=0.2)
        assert d["sessions_in_pool"] == 30
    assert near["mc"]["p_target"] > near["mc"]["p_stop"]
    assert far["mc"]["p_stop"] > far["mc"]["p_target"]
    again = j("nse-intraday-time-machine", "timemachine.py", *base, "--entry", "26000", "--stop", "25700", "--target", "26050")
    assert again["mc"] == near["mc"]  # seeded


def test_timemachine_untriggered_and_option(bars_dir):
    d = j("nse-intraday-time-machine", "timemachine.py", "--symbol", "NIFTY", "--side", "long", "--csv-dir", bars_dir,
          "--date", DAY, "--now", "14:50", "--price", "26000", "--entry", "27000", "--stop", "26900", "--target", "27200",
          "--replays", "500")
    assert d["mc"]["p_not_triggered"] > 95 and d["verdict"] == "NO TRADE"
    o = j("nse-intraday-time-machine", "timemachine.py", "--symbol", "NIFTY", "--instrument", "option", "--strike", "26000",
          "--option-type", "CE", "--expiry", "2026-12-22", "--iv", "13", "--side", "long", "--entered",
          "--csv-dir", bars_dir, "--date", DAY, "--now", "10:00", "--price", "26000",
          "--entry", "150", "--stop", "120", "--target", "210", "--replays", "1000")
    m = o["mc"]
    assert 100 < o["instrument_now"] < 250
    assert m["p_target"] + m["p_stop"] + m["p_squareoff"] == pytest.approx(100, abs=0.2)


def test_plan_handoff_chain(bars_dir, tmp_path):
    env = {"NSE_TRADING_HOME": str(tmp_path / "home")}
    jr = tmp_path / "journal.csv"
    d = j("nse-orb-scanner", "orb.py", "--symbols", "NIFTY", "--csv-dir", bars_dir, "--date", DAY, "--write-plan", "NIFTY", env=env)
    assert d["plan_written"]
    plan_file = tmp_path / "home" / "plan.json"
    p = json.loads(plan_file.read_text())
    assert p["schema"] == "nse-plan/1" and p["status"] == "triggered" and p["opening_range"]["high"] == 26060

    tm = j("nse-intraday-time-machine", "timemachine.py", "--csv-dir", bars_dir, "--now", "09:40", "--replays", "1000",
           "--write", env=env)
    assert tm["entered"] and tm["history"]["sessions"] >= 20
    assert "timemachine" in json.loads(plan_file.read_text())

    rc = j("nse-drawdown-circuit-breaker", "check.py", "--capital", "1000000", "--journal", jr, "--date", DAY, "--plan", env=env)
    assert rc["plan_check"]["result"] == "PASS" and rc["decision"] == "ALLOW"

    sz = j("nse-position-sizer", "size.py", "plan", "--capital", "1000000", "--risk-pct", "1", env=env)
    assert sz["mode"] == "plan:future" and sz["lot_size"] == 65
    assert sz["recommended_lots"] == 1  # 90 pts x 65 = 5,850 + charges < 10,000 budget
    p = json.loads(plan_file.read_text())
    assert p["size"]["quantity"] == 65 and p["qty"] == 65

    rc = j("nse-drawdown-circuit-breaker", "check.py", "--capital", "1000000", "--journal", jr, "--date", DAY, "--plan",
           "--daily-loss-pct", "0.5", env=env)
    assert rc["plan_check"]["result"] == "REDUCE"  # 5,850+ risk vs a 5,000 daily budget
    assert rc["plan_check"]["max_qty_within_budget"] == 0

    ja = j("nse-trade-journal", "journal.py", "--journal", jr, "add", "--plan", env=env, json_flag=False)
    assert ja["qty"] == 65 and ja["risk_rs"] == 5850
    p = json.loads(plan_file.read_text())
    assert p["journal_id"] == ja["added"] and p["status"] == "open"
    rows = (jr.read_text()).splitlines()
    assert "orb-15" in rows[1] and "NIFTY" in rows[1]

    ex = j("nse-exit-manager", "check_exits.py", "--plan", "--ltp", "25990", "--now", "2026-12-18T10:30", "--update", env=env)
    assert ex[0]["action"] == "EXIT" and "stop" in ex[0]["reason"].lower()
    assert json.loads(plan_file.read_text())["exit"]["action"] == "EXIT"


def test_size_plan_option_and_equity_short(tmp_path):
    env = {"NSE_TRADING_HOME": str(tmp_path)}
    PL.save(PL.new("NIFTY", "option", "long", 150, 110, 230, option={"strike": 26000, "option_type": "CE",
                                                                         "expiry": "2026-12-22"}), str(tmp_path / "plan.json"))
    d = j("nse-position-sizer", "size.py", "plan", "--plan", tmp_path / "plan.json", "--capital", "500000",
          "--size-factor", "0.5", env=env)
    assert d["mode"] == "plan:option-buy" and d["size_factor"] == 0.5 and d["risk_budget_rs"] == 2500
    PL.save(PL.new("SBIN", "equity_intraday", "short", 800, 808, 784), str(tmp_path / "s.json"))
    d = j("nse-position-sizer", "size.py", "plan", "--plan", tmp_path / "s.json", "--capital", "500000", env=env)
    assert d["quantity"] > 0 and "mirror" in d["note"]


def test_breakout_planner_writes_plan(tmp_path):
    synth.write(tmp_path / "d", "DIXON", synth.series(150, start=18000, seed=3))
    env = {"NSE_TRADING_HOME": str(tmp_path / "home")}
    d = j("nse-breakout-planner", "plan.py", "--symbol", "DIXON", "--pivot", "18450", "--stop", "17600", "--capital", "1000000",
          "--data-dir", tmp_path / "d", "--no-dhan", "--no-cache", "--as-of", "2026-12-18", "--write-plan", "DIXON", env=env)
    p = json.loads((tmp_path / "home" / "plan.json").read_text())
    assert p["instrument"] == "equity" and p["square_off"] is None and p["qty"] == d["plans"][0]["shares"]
