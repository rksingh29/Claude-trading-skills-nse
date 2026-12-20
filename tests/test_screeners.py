"""Phase 3 (swing screeners) tests on synthetic candles."""
import json
import math
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

import synth
from nse_core import screen as Sc

ROOT = Path(__file__).resolve().parents[1]


def j(skill, script, *args, env=None):
    cmd = [sys.executable, "-I", str(ROOT / "skills" / skill / "scripts" / script), *map(str, args), "--json"]
    r = subprocess.run(cmd, capture_output=True, text=True,
                       env={"HOME": "/nonexistent-home", "PATH": "/usr/bin:/bin", **(env or {})})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def leg(total, n):
    return [math.log(1 + total) / n] * n


@pytest.fixture(scope="module")
def mkt(tmp_path_factory):
    d = tmp_path_factory.mktemp("scr")
    n = 320
    vcp = [0.0025] * 250 + leg(-0.20, 12) + leg(0.22, 14) + leg(-0.10, 8) + leg(0.10, 10) + leg(-0.045, 6) + leg(0.04, 8)
    n = len(vcp)
    synth.write(d, "VCPSTK", synth.series(n, path=vcp, vol=0.0), vols=[1e6] * (n - 15) + [4e5] * 15)
    # momentum burst on the last day: +6% on double volume after a flat stretch
    burst = [0.0005] * (n - 1) + [math.log(1.06)]
    rows = synth.series(n, path=burst, vol=0.0)
    rows[-1] = (rows[-2][3], rows[-1][3] * 1.001, rows[-2][3] * 0.999, rows[-1][3], 0)
    synth.write(d, "BURST", rows, vols=[1e6] * (n - 1) + [3e6])
    for i in range(20):
        synth.write(d, f"S{i}", synth.series(n, drift=0.0003, seed=i))
    synth.write(d, "NIFTY_500", synth.series(n, drift=0.0004, vol=0.006, seed=77))
    syms = ["VCPSTK", "BURST"] + [f"S{i}" for i in range(20)]
    (d / "u.txt").write_text("\n".join(syms))
    (d / "n50.csv").write_text("Company Name,Industry,Symbol,Series,ISIN Code\nVcp Ltd,Capital Goods,VCPSTK,EQ,X\n")
    return d


def src_args(d):
    return ["--data-dir", d, "--no-dhan", "--no-cache", "--as-of", "2026-12-18"]


def test_weighted_return_and_ratings():
    up = [100 * 1.001 ** i for i in range(300)]
    flat = [100.0] * 300
    down = [100 * 0.999 ** i for i in range(300)]
    r = Sc.rs_ratings({"UP": up, "FLAT": flat, "DOWN": down})
    assert r == {"DOWN": 1, "FLAT": 50, "UP": 99}


def test_trend_template_passes_uptrend():
    rows = [{"date": str(i), "open": c, "high": c * 1.01, "low": c * 0.99, "close": c}
            for i, c in enumerate(100 * 1.002 ** k for k in range(300))]
    tt = Sc.trend_template(rows, rs_rating=90)
    assert tt["pass"], tt["failed"]
    assert not Sc.trend_template(rows, rs_rating=50)["pass"]


def test_named_universe_missing_offline(tmp_path, monkeypatch):
    class A: universe = "nifty50"; symbols = None; limit = None
    class Src: master_rows = None; notes = []
    monkeypatch.setattr(Sc, "UNIVERSE_DIR", tmp_path / "none")
    monkeypatch.setattr(Sc, "NAMED_URL", "http://127.0.0.1:9/{}")
    with pytest.raises(SystemExit) as e:
        Sc.load_symbols(A, Src)
    assert "niftyindices" in str(e.value)


def test_combined_universe_tags(mkt):
    class A: universe = f"{mkt / 'n50.csv'},{mkt / 'u.txt'}"; symbols = None; limit = None
    class Src: master_rows = None; notes = []
    syms, meta = Sc.load_symbols(A, Src)
    assert syms[0] == "VCPSTK" and len(syms) == 22 and len(set(syms)) == 22
    assert meta["VCPSTK"]["industry"] == "Capital Goods"


def test_rank(mkt):
    out = j("nse-relative-strength", "rank.py", "--universe", mkt / "u.txt", *src_args(mkt), "--top", 5)
    assert out["ranked"] == 22 and len(out["top"]) == 5
    assert out["top"][0]["rs_rating"] == 99


def test_vcp_finds_pattern(mkt):
    out = j("nse-vcp-screener", "vcp.py", "--universe", mkt / "u.txt", *src_args(mkt), "--min-turnover", 0)
    found = {x["symbol"]: x for x in out["vcp"]}
    assert "VCPSTK" in found
    v = found["VCPSTK"]
    assert v["n_contractions"] >= 2 and v["stop"] < v["pivot"]
    depths = [c["depth_pct"] for c in v["contractions"]]
    assert depths == sorted(depths, reverse=True)


def test_burst(mkt):
    out = j("nse-momentum-burst", "burst.py", "--universe", mkt / "u.txt", *src_args(mkt), "--min-turnover", 0)
    hit = {x["symbol"]: x for x in out["hits"]}
    assert "BURST" in hit and "burst" in hit["BURST"]["hits"]
    assert hit["BURST"]["gain_pct"] == pytest.approx(6, abs=0.1)


def test_planner_manual():
    out = j("nse-breakout-planner", "plan.py", "--symbol", "ABC", "--pivot", 1000, "--stop", 950,
            "--capital", 1000000, "--no-dhan", "--no-cache")
    p = out["plans"][0]
    assert p["entry"] == 1001.0 and p["stop"] == 950.0
    # Rs 10,000 risk / (51 + charges) per share
    assert 180 <= p["shares"] <= 196 and p["risk_rs"] <= 10000
    assert p["targets"]["2R"] == pytest.approx(1001 + 2 * 51, abs=0.06)


def test_planner_stop_cap_and_from_vcp(mkt, tmp_path):
    out = j("nse-breakout-planner", "plan.py", "--symbol", "ABC", "--pivot", 1000, "--stop", 800,
            "--capital", 1000000, "--no-dhan", "--no-cache")
    assert out["plans"][0]["stop"] == pytest.approx(1001 * 0.92, abs=0.06)
    vcp = j("nse-vcp-screener", "vcp.py", "--universe", mkt / "u.txt", *src_args(mkt), "--min-turnover", 0)
    f = tmp_path / "vcp.json"
    f.write_text(json.dumps(vcp))
    out = j("nse-breakout-planner", "plan.py", "--from-vcp", f, "--capital", 1000000, "--size-factor", 0.5, *src_args(mkt))
    p = out["plans"][0]
    assert p["symbol"] == "VCPSTK" and p["action"].startswith("WAIT") and p["risk_rs"] <= 5000


def test_canslim(mkt, tmp_path):
    f = tmp_path / "results.csv"
    lines = ["symbol,period,eps,sales"]
    # 9 quarters, EPS growing ~10% a quarter (≈46% YoY), sales ~30% YoY
    quarters = ["2024-12-31", "Mar 2025", "Q1FY26", "Q2FY26", "Q3FY26", "Q4FY26", "Q1FY27", "Q2FY27"]
    for k, per in enumerate(quarters):
        lines.append(f"VCPSTK,{per},{10 * 1.1 ** k:.2f},{1000 * 1.07 ** k:.0f}")
        lines.append(f"S1,{per},{10 * 0.97 ** k:.2f},{1000:.0f}")
    f.write_text("\n".join(lines))
    out = j("nse-canslim-screener", "canslim.py", "--fundamentals", f, "--universe", mkt / "u.txt", *src_args(mkt))
    by = {x["symbol"]: x for x in out["results"]}
    assert by["VCPSTK"]["letters"]["C"] is True and by["VCPSTK"]["letters"]["A"] is True
    assert by["S1"]["letters"]["C"] is False
    assert by["VCPSTK"]["score"] > by["S1"]["score"]


def test_period_parsing():
    sys.path.insert(0, str(ROOT / "skills" / "nse-canslim-screener" / "scripts"))
    import canslim
    assert canslim.parse_period("Q2FY27") == date(2026, 9, 30)
    assert canslim.parse_period("Q4FY26") == date(2026, 3, 31)
    assert canslim.parse_period("Sep 2026") == date(2026, 9, 30)
    assert canslim.parse_period("2026-06-30") == date(2026, 6, 30)


def test_earnings_reaction(mkt, tmp_path):
    f = tmp_path / "ev.csv"
    f.write_text("symbol,date,time\nBURST,17-Dec-2026,post\nS3,2026-06-10,pre\n")
    out = j("nse-earnings-reaction", "earnings.py", "--events", f, *src_args(mkt))
    c = {x["symbol"]: x for x in out["candidates"]}
    assert "BURST" in c and c["BURST"]["side"] == "long" and c["BURST"]["reaction_date"] == "2026-12-18"
    assert out["measured"] == 2 and out["drift_stats"]
