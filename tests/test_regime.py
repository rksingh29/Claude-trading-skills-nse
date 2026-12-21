"""Phase 2 (market regime) tests on synthetic candles and NSE-format report fixtures."""
import json
import math
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

import synth
from nse_core import indicators as I, market as M, participants as P

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"


def run(skill, script, *args, ok=True):
    cmd = [sys.executable, "-I", str(ROOT / "skills" / skill / "scripts" / script), *map(str, args)]
    r = subprocess.run(cmd, capture_output=True, text=True, env={"HOME": "/nonexistent-home", "PATH": "/usr/bin:/bin"})
    if ok:
        assert r.returncode == 0, r.stderr
    return r


def j(skill, script, *args):
    return json.loads(run(skill, script, *args, "--json").stdout)


# ---------------- indicators ----------------
def test_sma_ema_rsi():
    xs = list(range(1, 31))
    assert I.sma(xs, 5)[4] == 3 and I.sma(xs, 5)[3] is None
    assert I.ema(xs, 10)[-1] == pytest.approx(25.5, abs=0.01)
    assert I.rsi(xs, 14)[-1] == 100.0
    down = xs[::-1]
    assert I.rsi(down, 14)[-1] == 0.0


def test_realized_vol_constant_returns_zero():
    c = [100 * 1.01 ** i for i in range(30)]
    assert I.realized_vol(c, 20)[-1] == pytest.approx(0, abs=1e-9)


def test_percentile_rank():
    assert I.percentile_rank([10, 20, 30, 40], 30) == 75


# ---------------- market plumbing ----------------
def test_canonical_names():
    assert M.canonical("nifty") == "NIFTY 50"
    assert M.canonical("BANKNIFTY") == "NIFTY BANK"
    assert M.canonical("cnxit") == "NIFTY IT"
    assert M.canonical("India VIX") == "INDIA VIX"


def test_index_ids_from_master():
    rows = [{"SEM_EXM_EXCH_ID": "NSE", "SEM_INSTRUMENT_NAME": "INDEX", "SEM_SMST_SECURITY_ID": "29",
             "SEM_TRADING_SYMBOL": "NIFTYIT", "SEM_CUSTOM_SYMBOL": "Nifty IT"},
            {"SEM_EXM_EXCH_ID": "NSE", "SEM_INSTRUMENT_NAME": "INDEX", "SEM_SMST_SECURITY_ID": "21",
             "SEM_TRADING_SYMBOL": "INDIA VIX", "SEM_CUSTOM_SYMBOL": "India VIX"}]
    m = M.index_ids_from_master(rows)
    assert m == {"NIFTY IT": 29, "INDIA VIX": 21}
    assert M.index_id("NIFTY", rows) == 13
    with pytest.raises(KeyError):
        M.index_id("NIFTY METAL", rows)


def test_nearest_future_and_fno_list():
    rows = [
        {"SEM_EXM_EXCH_ID": "NSE", "SEM_INSTRUMENT_NAME": "FUTIDX", "SEM_SMST_SECURITY_ID": "111",
         "SEM_TRADING_SYMBOL": "NIFTY-Jan2027-FUT", "SEM_EXPIRY_DATE": "2027-01-26 14:30:00", "SM_SYMBOL_NAME": "NIFTY"},
        {"SEM_EXM_EXCH_ID": "NSE", "SEM_INSTRUMENT_NAME": "FUTIDX", "SEM_SMST_SECURITY_ID": "110",
         "SEM_TRADING_SYMBOL": "NIFTY-Dec2026-FUT", "SEM_EXPIRY_DATE": "2026-12-29 14:30:00", "SM_SYMBOL_NAME": "NIFTY"},
        {"SEM_EXM_EXCH_ID": "NSE", "SEM_INSTRUMENT_NAME": "FUTSTK", "SEM_SMST_SECURITY_ID": "5",
         "SEM_TRADING_SYMBOL": "RELIANCE-Dec2026-FUT", "SEM_EXPIRY_DATE": "2026-12-29", "SM_SYMBOL_NAME": "RELIANCE"},
    ]
    f = M.nearest_future("NIFTY", rows, date(2026, 12, 18))
    assert f["security_id"] == "110" and f["expiry"] == "2026-12-29"
    assert M.nearest_future("NIFTY", rows, date(2026, 12, 30))["security_id"] == "111"
    assert M.fno_stocks(rows) == ["RELIANCE"]


class FakeClient:
    def __init__(self):
        self.calls = 0

    def daily(self, sid, seg, ins, frm, to, **kw):
        self.calls += 1
        rows = synth.series(300, seed=int(sid))
        days = synth.trading_days(date(2026, 12, 18), 300)
        return [{"datetime": d.isoformat() + "T00:00:00+05:30", "open": r[0], "high": r[1], "low": r[2],
                 "close": r[3], "volume": 0, "oi": None} for d, r in zip(days, rows)]


def test_candle_source_caches(tmp_path):
    c = FakeClient()
    src = M.CandleSource(client=c, cache_dir=tmp_path, today=date(2026, 12, 18))
    a = src.daily("NIFTY", 200)
    b = src.daily("NIFTY 50", 200)
    assert c.calls == 1 and len(a) == len(b) > 100
    assert (tmp_path / "NIFTY_50.csv").exists()


def test_candle_source_csv_beats_dhan(tmp_path):
    synth.write(tmp_path, "NIFTY_50", synth.series(100))
    c = FakeClient()
    src = M.CandleSource(data_dir=tmp_path, client=c, cache_dir=tmp_path / "cache", today=date(2026, 12, 18))
    assert len(src.daily("nifty", 60)) > 50 and c.calls == 0


# ---------------- NSE reports ----------------
def test_participant_oi_parse():
    rep = P.parse_participant_oi(FIX / "nse" / "fao_participant_oi_18122026.csv")
    assert rep["date"] == date(2026, 12, 18)
    fii = rep["rows"]["FII"]
    assert fii["fut_idx_long"] == 82000 and fii["fut_idx_short"] == 215000
    d = P.derived(fii)
    assert d["fut_idx_long_pct"] == pytest.approx(27.6, abs=0.1)
    assert d["idx_opt_bias"] == (950000 - 800000) - (900000 - 750000)


def test_cash_flows_long_and_wide(tmp_path):
    rows = P.parse_cash_flows(FIX / "nse" / "fii_dii_cash.csv")
    assert len(rows) == 4 and rows[0]["fii_net"] == -2499.75 and rows[-1]["dii_net"] == -300
    w = tmp_path / "w.csv"
    w.write_text("Date,FII Net Purchase/Sales,DII Net\n2026-12-18,-1200,900\n")
    r = P.parse_cash_flows(w)
    assert r[0]["fii_net"] == -1200 and r[0]["dii_net"] == 900


# ---------------- skills ----------------
@pytest.fixture(scope="module")
def data(tmp_path_factory):
    d = tmp_path_factory.mktemp("candles")
    syms = []
    for i in range(30):
        s = f"STK{i}"
        syms.append(s)
        synth.write(d, s, synth.series(450, drift=0.0012 if i < 22 else -0.001, seed=i))
    up = synth.series(450, drift=0.0009, vol=0.008, seed=7)
    synth.write(d, "NIFTY_50", up)
    synth.write(d, "NIFTY_500", up)
    synth.write(d, "NIFTY_BANK", synth.series(450, drift=0.0012, vol=0.01, seed=8))
    synth.write(d, "NIFTY_FIN_SERVICE", synth.series(450, drift=0.0, vol=0.01, seed=9))
    synth.write(d, "NIFTY_MIDCAP_SELECT", synth.series(450, drift=-0.0015, vol=0.01, seed=10))
    synth.write(d, "NIFTY_IT", synth.series(450, drift=-0.001, vol=0.01, seed=11))
    synth.write(d, "NIFTY_METAL", synth.series(450, drift=0.004, vol=0.01, seed=12))
    synth.write(d, "NIFTY_FMCG", synth.series(450, drift=0.0, vol=0.006, seed=13))
    vix = [(14, 15, 13, 14 + 3 * math.sin(i / 20) + (6 if i > 440 else 0), 0) for i in range(450)]
    synth.write(d, "INDIA_VIX", vix)
    (d / "uni.txt").write_text("\n".join(syms))
    return d


def test_breadth(data):
    out = j("nse-market-breadth", "breadth.py", "--universe", data / "uni.txt", "--data-dir", data,
            "--no-dhan", "--no-cache", "--as-of", "2026-12-18")
    assert out["stocks_used"] == 30 and out["as_of"] == "2026-12-18"
    t = out["today"]
    assert t["advances"] + t["declines"] + t["unchanged"] == 30
    assert 0 <= out["regime"]["score"] <= 100
    assert t["pct_above_200"] > 50  # 22 of 30 trend up


def test_trend(data):
    out = j("nse-uptrend-analyzer", "trend.py", "--data-dir", data, "--no-dhan", "--no-cache", "--as-of", "2026-12-18")
    by = {x["index"]: x for x in out["indices"]}
    assert set(by) >= {"NIFTY 50", "NIFTY BANK", "NIFTY MIDCAP SELECT"}
    assert by["NIFTY MIDCAP SELECT"]["score"] < by["NIFTY BANK"]["score"]
    assert out["regime"]["basis"] == "NIFTY 50"


def test_ftd_detects_follow_through(tmp_path):
    # rise 200 days, fall 12% over 30, bottom, day1, quiet days, then +2% on day 5 with higher volume
    path = [0.001] * 200 + [-0.0045] * 30 + [0.003, 0.001, -0.0005, 0.002, 0.02] + [0.002] * 5
    vols = [1e6] * 234 + [2e6] + [1e6] * 5
    synth.write(tmp_path, "NIFTY_50", synth.series(len(path), path=path, vol=0.0), vols=vols)
    out = j("nse-ftd-detector", "ftd.py", "--data-dir", tmp_path, "--no-dhan", "--no-cache", "--volume-proxy", "NONE",
            "--as-of", "2026-12-18")
    assert out["state"] == "ftd" and out["volume_checked"]
    assert any("FOLLOW-THROUGH" in e["event"] for e in out["events"])


def test_ftd_correction_no_ftd(tmp_path):
    path = [0.001] * 200 + [-0.004] * 40
    synth.write(tmp_path, "NIFTY_50", synth.series(len(path), path=path, vol=0.0, volume=0), vols=[0] * 240)
    out = j("nse-ftd-detector", "ftd.py", "--data-dir", tmp_path, "--no-dhan", "--no-cache", "--volume-proxy", "NONE")
    assert out["state"] == "correction" and not out["volume_checked"]
    assert out["regime"]["score"] <= 20


def test_sectors(data):
    out = j("nse-sector-rotation", "sectors.py", "--data-dir", data, "--no-dhan", "--no-cache",
            "--sectors", "NIFTY IT,NIFTY METAL,NIFTY FMCG,NIFTY BANK", "--as-of", "2026-12-18")
    names = [s["sector"] for s in out["sectors"]]
    assert names[0] == "NIFTY METAL" and names[-1] == "NIFTY IT"
    assert all(s["quadrant"] in ("Leading", "Weakening", "Lagging", "Improving") for s in out["sectors"])


def test_vix_with_term_structure(data, tmp_path):
    sys.path.insert(0, str(ROOT / "core"))
    from nse_core import io
    from nse_core.dhan_client import chain_to_rows
    raw = json.loads((FIX / "dhan_chain.json").read_text())
    near, far = tmp_path / "n.csv", tmp_path / "f.csv"
    io.save_chain(near, chain_to_rows(raw, "2026-12-22"))
    ch = chain_to_rows(raw, "2027-01-26")
    for r in ch["rows"]:
        r["iv"] = (r["iv"] or 0.1) + 0.02
    io.save_chain(far, ch)
    out = j("nse-vix-regime", "vix.py", "--data-dir", data, "--no-dhan", "--no-cache", "--chains", near, far)
    assert out["band"] in ("Elevated", "High (stress)") and out["percentile_1y"] > 90
    assert out["term_structure"]["shape"].startswith("contango")
    assert out["implied_move"]["1d"]["points"] > 0
    assert out["regime"]["premium_selling"] in ("favourable", "neutral", "caution", "avoid")


def test_flows():
    out = j("nse-fii-dii-flows", "flows.py", "--participant-oi", str(FIX / "nse" / "fao_participant_oi_*.csv"),
            "--cash", FIX / "nse" / "fii_dii_cash.csv")
    oi = out["participant_oi"]
    assert oi["days"] == 2 and oi["latest"]["date"] == "2026-12-18"
    assert oi["fii_fut_net_change"] == (82000 - 215000) - (70000 - 230000)
    assert out["cash"]["fii_5d"] == pytest.approx(-4799.75)
    assert out["cash"]["fii_streak"] == {"days": 1, "side": "buying"}
    assert out["regime"]["label"] in ("Supportive", "Neutral", "Headwind")


def test_exposure_combines_and_caps(tmp_path):
    def w(name, obj):
        p = tmp_path / f"{name}.json"
        p.write_text(json.dumps(obj))
        return p
    t = w("t", {"as_of": "2026-12-18", "regime": {"score": 90, "label": "Strong uptrend"}})
    b = w("b", {"as_of": "2026-12-18", "regime": {"score": 80, "label": "Strong"}})
    f = w("f", {"as_of": "2026-12-18", "regime": {"score": 20, "label": "Correction", "state": "correction"}})
    v = w("v", {"as_of": "2026-12-18", "spike": False, "percentile_1y": 50,
                "regime": {"score": 50, "label": "Normal", "premium_selling": "caution"}})
    out = j("nse-exposure-coach", "exposure.py", "--trend", t, "--breadth", b, "--ftd", f, "--vix", v,
            "--date", "2026-12-18", "--style", "option-selling")
    assert out["score"] == 40 and any("capped" in n for n in out["notes"])
    assert out["size_factor"] == 0.25  # 0.5 band x 0.5 caution
    cb = w("c", {"decision": "HALT", "size_factor": 0.0})
    out = j("nse-exposure-coach", "exposure.py", "--trend", t, "--circuit", cb, "--date", "2026-12-25")
    assert out["size_factor"] == 0.0 and out["stale"] and "breadth" in out["missing"]


def test_oi_futures(tmp_path):
    p = tmp_path / "fut.csv"
    lines = ["datetime,open,high,low,close,volume,oi"]
    px, oi = 26000.0, 1_000_000
    for i in range(12):
        px *= 1.002; oi = int(oi * 1.01)  # rising price, rising OI
        lines.append(f"2026-12-18 09:{15 + 5 * i:02d},{px},{px},{px},{px},1000,{oi}")
    p.write_text("\n".join(lines))
    out = j("nse-intraday-oi-monitor", "oi_monitor.py", "futures", "--csv", p)
    assert out["session"]["signal"] == "Long build-up" and out["tally"]["Long build-up"] == 11


def test_oi_chain_vs_prev_day(tmp_path):
    sys.path.insert(0, str(ROOT / "core"))
    from nse_core import io
    from nse_core.dhan_client import chain_to_rows
    p = tmp_path / "c.csv"
    io.save_chain(p, chain_to_rows(json.loads((FIX / "dhan_chain.json").read_text()), "2026-12-22"))
    out = j("nse-intraday-oi-monitor", "oi_monitor.py", "chain", "--chain", p)
    assert out["rows"] and out["read"]
    assert all(r["signal"] for r in out["rows"])


def test_sensex_future_is_on_bse():
    from nse_core import intraday as D
    rows = [
        {"SEM_EXM_EXCH_ID": "BSE", "SEM_INSTRUMENT_NAME": "FUTIDX", "SEM_SMST_SECURITY_ID": "1170",
         "SEM_TRADING_SYMBOL": "SENSEX-Dec2026-FUT", "SEM_EXPIRY_DATE": "2026-12-24 14:30:00", "SM_SYMBOL_NAME": "SENSEX"},
        {"SEM_EXM_EXCH_ID": "NSE", "SEM_INSTRUMENT_NAME": "FUTIDX", "SEM_SMST_SECURITY_ID": "110",
         "SEM_TRADING_SYMBOL": "NIFTY-Dec2026-FUT", "SEM_EXPIRY_DATE": "2026-12-29 14:30:00", "SM_SYMBOL_NAME": "NIFTY"},
    ]
    f = D.resolve_intraday("SENSEX", rows, date(2026, 12, 21))
    assert f["security_id"] == "1170" and f["segment"] == "BSE_FNO" and f["lot_size"] == 20
    assert D.resolve_intraday("NIFTY", rows, date(2026, 12, 21))["segment"] == "NSE_FNO"
