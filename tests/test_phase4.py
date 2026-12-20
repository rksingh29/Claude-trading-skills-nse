"""Phase 4 tests: tax helper, analysis ports, research and review ports."""
import json
import math
import random
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

import synth

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"


def j(skill, script, *args, env=None):
    cmd = [sys.executable, "-I", str(ROOT / "skills" / skill / "scripts" / script), *map(str, args), "--json"]
    r = subprocess.run(cmd, capture_output=True, text=True,
                       env={"HOME": "/nonexistent-home", "PATH": "/usr/bin:/bin", **(env or {})})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


SRC = ["--no-dhan", "--no-cache", "--as-of", "2026-12-18"]


# ---------------- tax ----------------
@pytest.fixture
def pnl(tmp_path):
    p = tmp_path / "pnl.csv"
    p.write_text("date,category,pnl,charges\n2025-05-10,fno,-250000,30000\n2025-08-11,fno,180000,20000\n"
                 "2025-11-12,intraday,-20000,2000\n2026-01-15,stcg,90000,1000\n2026-02-20,ltcg,300000,1500\n"
                 "2026-04-02,fno,999999,0\n")
    return p


def test_tax_setoff_and_new_regime(pnl):
    d = j("nse-fno-tax-helper", "tax.py", "--fy", "2025-26", "--pnl", pnl, "--salary", 1500000, "--other-income", 50000,
          "--expenses", 12000)
    assert d["business_turnover"] == 450000 and not d["audit"]["required"]
    assert d["fno_net_after_charges_and_expenses"] == -132000
    assert d["carry_forward"]["speculative"] == 22000 and d["carry_forward"]["non_speculative"] == 0
    new = next(t for t in d["tax"] if t["regime"] == "new")
    # 14.25L slab income -> 93,750; STCG 7,000 @20%; LTCG 173,500 @12.5%; +4% cess
    assert new["tax_on_normal"] == 93750 and new["tax_stcg"] == 1400 and new["tax_ltcg"] == 21688
    assert new["total_tax"] == round((93750 + 1400 + 21687.5) * 1.04)
    assert d["best_regime"] == "new"


def test_tax_rebate_and_audit_flags(tmp_path):
    p = tmp_path / "p.csv"
    p.write_text("date,category,pnl,charges\n2026-06-01,fno,500000,10000\n")
    d = j("nse-fno-tax-helper", "tax.py", "--fy", "2026-27", "--pnl", p, "--regime", "new")
    assert d["tax"][0]["total_tax"] == 0  # under Rs 12 lakh: full 87A rebate
    q = tmp_path / "q.csv"
    q.write_text("date,category,pnl,charges\n2026-06-01,fno,-300000,10000\n2026-07-01,fno,320000,10000\n")
    d = j("nse-fno-tax-helper", "tax.py", "--fy", "2026-27", "--pnl", q, "--salary", 900000, "--prior-44ad")
    assert d["audit"]["required"] and "44AB(e)" in d["audit"]["why"][0]
    assert "Act 2025" in d["law"]


def test_tax_from_journal(tmp_path):
    jr = tmp_path / "j.csv"
    sys.path.insert(0, str(ROOT / "core"))
    from nse_core import journal as J
    rows = [{c: "" for c in J.COLUMNS} | {"id": "a", "status": "closed", "opened_at": "2026-05-04T10:00:00+05:30",
             "closed_at": "2026-05-04T14:00:00+05:30", "instrument": "option", "gross_pnl": "10000", "charges": "500", "net_pnl": "9500"},
            {c: "" for c in J.COLUMNS} | {"id": "b", "status": "closed", "opened_at": "2026-05-05T10:00:00+05:30",
             "closed_at": "2026-05-05T11:00:00+05:30", "instrument": "equity_intraday", "gross_pnl": "-3000", "charges": "100", "net_pnl": "-3100"}]
    J.save(rows, str(jr))
    d = j("nse-fno-tax-helper", "tax.py", "--fy", "2026-27", "--journal", jr)
    assert d["segments"]["fno"]["trades"] == 1 and d["segments"]["intraday"]["turnover"] == 3000


# ---------------- analysis ----------------
@pytest.fixture(scope="module")
def cdir(tmp_path_factory):
    d = tmp_path_factory.mktemp("p4")
    synth.write(d, "NIFTY_50", synth.series(400, start=26000, drift=0.0004, vol=0.009, seed=3))
    synth.write(d, "INDIA_VIX", [(14, 15, 13, 14 + math.sin(i / 9), 0) for i in range(400)])
    rnd = random.Random(5)
    # cointegrated pair: B random walk, A = 1.5*B in logs + stationary noise; C independent
    lb, la, lc = [], [], []
    x, y = 0.0, 0.0
    e = 0.0
    for i in range(400):
        x += rnd.gauss(0, 0.012)
        e = 0.8 * e + rnd.gauss(0, 0.01)
        y += rnd.gauss(0, 0.012)
        lb.append(x); la.append(1.5 * x + e + (0.06 if i == 399 else 0)); lc.append(y)
    for name, path in (("AAA", la), ("BBB", lb), ("CCC", lc)):
        rows = [(100 * math.exp(v), 100 * math.exp(v) * 1.005, 100 * math.exp(v) * 0.995, 100 * math.exp(v), 1e6) for v in path]
        synth.write(d, name, rows)
    synth.write(d, "RELIANCE", synth.series(400, start=1500, vol=0.015, seed=8))
    synth.write(d, "TCS", synth.series(400, start=3500, vol=0.008, seed=9))
    return d


def test_levels(cdir):
    d = j("nse-technical-analyst", "levels.py", "--symbol", "NIFTY", "--data-dir", cdir, *SRC)
    c = d["cpr"]
    assert c["bc"] <= c["pivot"] <= c["tc"] or abs(c["tc"] - c["bc"]) < 1e-6
    fp = d["floor_pivots"]
    assert fp["S3"] < fp["S2"] < fp["S1"] < fp["P"] < fp["R1"] < fp["R2"] < fp["R3"]
    assert d["previous_week"] and d["previous_month"]


def test_scenario_put_spread(tmp_path):
    b = tmp_path / "book.csv"
    b.write_text("underlying,type,qty,strike,expiry,entry,iv\nNIFTY,PE,-65,25500,2026-12-29,60,14\nNIFTY,PE,65,25000,2026-12-29,20,16\n")
    d = j("nse-scenario-analyzer", "scenario.py", "--positions", b, "--spot", "NIFTY=26000", "--as-of", "2026-12-18",
          "--moves=-10,-5,0,5", "--iv-shifts=0,10")
    row0 = d["grid"][0]["pnl"]
    assert row0[0] < row0[1] < row0[2] <= row0[3] + 1   # bull put spread loses as Nifty falls
    width_loss = 500 * 65
    assert row0[0] > -width_loss - 5000                 # defined risk: loss capped near the spread width
    assert d["greeks"]["delta_rs_per_1pct"] > 0 and not d["naked_short_options"]


def test_voltarget(cdir):
    d = j("nse-volatility-target-sizer", "voltarget.py", "--symbols", "RELIANCE,TCS", "--capital", 1000000,
          "--target-vol", 10, "--data-dir", cdir, *SRC)
    by = {r["symbol"]: r for r in d["positions"]}
    assert by["TCS"]["notional_rs"] > by["RELIANCE"]["notional_rs"]  # calmer stock gets more capital
    assert by["RELIANCE"]["vol_used"] >= max(by["RELIANCE"]["vol_20d"], by["RELIANCE"]["vol_60d"])
    f = j("nse-volatility-target-sizer", "voltarget.py", "--symbols", "NIFTY", "--capital", 5000000, "--target-vol", 15,
          "--futures", "--use-vix", "--max-leverage", 0, "--data-dir", cdir, *SRC)
    assert f["positions"][0]["lot_size"] == 65 and f["positions"][0]["lots"] >= 1


def test_pairs(cdir):
    d = j("nse-pair-trade-screener", "pairs.py", "--symbols", "AAA,BBB,CCC", "--min-corr", 0.3, "--data-dir", cdir, *SRC)
    names = [p["pair"] for p in d["pairs"]]
    assert "AAA:BBB" in names and "BBB:CCC" not in names
    ab = next(p for p in d["pairs"] if p["pair"] == "AAA:BBB")
    assert 1.3 < ab["hedge_ratio"] < 1.7 and ab["cointegrated"] and ab["z"] > 2 and ab["signal"].startswith("ENTER: short AAA")


# ---------------- research and review ----------------
def test_event_study(tmp_path):
    rnd = random.Random(1)
    path, rows_path = [], []
    for i in range(1000):
        # Mondays (i % 5 == 0) drift up strongly the next day
        path.append(0.01 if i % 5 == 1 else rnd.gauss(0, 0.004))
    synth.write(tmp_path, "NIFTY_50", synth.series(1000, path=path, vol=0.0))
    from datetime import date as _d
    days = synth.trading_days(_d(2026, 12, 18), 1000)
    dow_target = days[0].weekday()  # index 0 weekday; i%5==0 days share it
    d = j("nse-edge-research", "event_study.py", "--symbols", "NIFTY", "--signal", f"dow == {dow_target}",
          "--horizons", "1,5", "--data-dir", tmp_path, *SRC)
    h1 = d["results"][0]
    assert h1["events"] >= 150 and h1["mean"] > 0.5 and d["verdict"]["label"] == "CANDIDATE EDGE"
    bad = subprocess.run([sys.executable, "-I", str(ROOT / "skills/nse-edge-research/scripts/event_study.py"),
                          "--symbols", "NIFTY", "--signal", "__import__('os')", "--data-dir", tmp_path, *SRC],
                         capture_output=True, text=True)
    assert bad.returncode != 0 and "not allowed" in bad.stderr


def test_weekly_digest(tmp_path):
    sys.path.insert(0, str(ROOT / "core"))
    from nse_core import journal as J
    base = {c: "" for c in J.COLUMNS}
    rows = [base | {"id": "w1", "status": "closed", "opened_at": "2026-12-14T09:30:00+05:30", "closed_at": "2026-12-14T10:00:00+05:30",
                    "contract": "NIFTY 26000 CE", "underlying": "NIFTY", "setup": "orb", "net_pnl": "-3000", "gross_pnl": "-2800",
                    "charges": "200", "r_multiple": "-1.5", "stop": "80", "risk_rs": "2000"},
            base | {"id": "w2", "status": "closed", "opened_at": "2026-12-14T10:05:00+05:30", "closed_at": "2026-12-15T11:00:00+05:30",
                    "contract": "NIFTY 25900 PE", "underlying": "NIFTY", "setup": "vwap", "net_pnl": "6000", "gross_pnl": "6300",
                    "charges": "300", "r_multiple": "2", "stop": "", "risk_rs": "3000"}]
    jr = tmp_path / "j.csv"
    J.save(rows, str(jr))
    d = j("nse-weekly-digest", "digest.py", "--journal", jr, "--week-of", "2026-12-16")
    assert d["week_stats"]["net"] == 3000 and d["week_stats"]["trades"] == 2
    txt = " ".join(d["process"])
    assert "without a stop" in txt and "1.2R" in txt and "revenge" in txt
    assert any(x.startswith("NIFTY") for x in d["next_week_expiries"])


def test_calendar(tmp_path):
    ev = tmp_path / "ev.csv"
    ev.write_text("date,event,time,impact\n2026-12-22,Test results day,16:00,high\n")
    d = j("nse-economic-calendar", "calendar_india.py", "--from", "2026-12-01", "--days", 30, "--events", ev)
    names = [e["event"] for e in d["events"]]
    assert any("RBI MPC" in n for n in names) and any("CPI" in n for n in names)
    assert any("Nifty weekly expiry" in n for n in names)
    t = next(e for e in d["events"] if e["event"] == "Test results day")
    assert t.get("near_expiry")  # Tue 22 Dec is a Nifty expiry


def test_dividends(cdir, tmp_path):
    ca = tmp_path / "ca.csv"
    lines = ["SYMBOL,COMPANY NAME,SERIES,PURPOSE,FACE VALUE,EX-DATE,RECORD DATE"]
    for y in range(2019, 2027):
        lines.append(f"TCS,Tata Consultancy,EQ,Final Dividend - Rs {20 + 4 * (y - 2019)} Per Share,1,15-Jun-{y},15-Jun-{y}")
        lines.append(f"TCS,Tata Consultancy,EQ,Interim Dividend - Rs 10 Per Share,1,15-Oct-{y},15-Oct-{y}")
    lines.append("RELIANCE,Reliance,EQ,Dividend - Re 0.50 Per Share / Special Dividend - Rs 5 Per Share,10,20-Aug-2026,20-Aug-2026")
    lines.append("TCS,Tata Consultancy,EQ,Interim Dividend - Rs 11 Per Share,1,08-Jan-2027,08-Jan-2027")
    ca.write_text("\n".join(lines))
    d = j("nse-dividend-screener", "dividends.py", "--actions", ca, "--data-dir", cdir, "--upcoming", 30, *SRC)
    by = {r["symbol"]: r for r in d["passed"]}
    assert by["TCS"]["ttm_dps"] == 48 + 10 and by["TCS"]["years_paid"] >= 7 and by["TCS"]["cuts"] == 0
    assert by["RELIANCE"]["ttm_dps"] == 0.5 and by["RELIANCE"]["specials_ttm"] == 1
    assert d["upcoming_ex_dates"][0]["symbol"] == "TCS"
