"""nse-portfolio and the read-only Dhan client."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from nse_core import journal as J
from nse_core import portfolio as P
from nse_core.dhan_client import READ_ONLY_GET, READ_ONLY_POST, DhanClient, ReadOnlyViolation

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures" / "dhan_portfolio.json"
RAW = json.loads(FIX.read_text())


def client(calls):
    def post(url, headers, body):
        calls.append(("POST", url))
        return 200, b'{"data": {}}'

    def get(url, headers):
        calls.append(("GET", url))
        key = url.rsplit("/", 1)[-1]
        return 200, json.dumps(RAW.get(key, RAW.get("fundlimit") if key == "fundlimit" else [])).encode()
    return DhanClient("cid", "tok", transport=post, get_transport=get)


# ---------------- read-only by construction ----------------
@pytest.mark.parametrize("ep", ["/orders", "/orders/123", "/super/orders", "/forever/orders", "/positions/convert",
                                "/killswitch", "/margincalculator"])
def test_post_refuses_anything_but_data(ep):
    calls = []
    with pytest.raises(ReadOnlyViolation):
        client(calls).post(ep, {})
    assert calls == []


@pytest.mark.parametrize("ep", ["/orders", "/orders/123", "/positions/convert", "/edis/tpin"])
def test_get_refuses_anything_but_portfolio(ep):
    calls = []
    with pytest.raises(ReadOnlyViolation):
        client(calls).get(ep)
    assert calls == []


def test_allowlists_have_no_order_endpoints():
    for ep in READ_ONLY_POST | READ_ONLY_GET:
        assert "order" not in ep and "convert" not in ep and "kill" not in ep


def test_no_write_http_methods_anywhere():
    """No core or skill code builds a PUT/DELETE request or names an order endpoint."""
    files = list((ROOT / "core" / "nse_core").glob("*.py")) + [
        p for p in (ROOT / "skills").glob("*/scripts/*.py")]
    bad = re.compile(r"method\s*=\s*['\"](PUT|DELETE|PATCH)['\"]|['\"]/(super/|forever/)?orders\b")
    hits = [str(f) for f in files if bad.search(f.read_text(encoding="utf-8"))]
    assert hits == []


# ---------------- normalisers ----------------
def test_positions_normalised():
    pos = P.normalise_positions(RAW["positions"])
    ce, fut, sbin = pos
    assert ce["instrument"] == "option" and ce["option_type"] == "CE" and ce["strike"] == 26000
    assert ce["side"] == "long" and ce["entry"] == 120 and ce["intraday"] and ce["expiry"] == "2026-12-22"
    assert fut["instrument"] == "future" and fut["side"] == "flat" and fut["realized_pnl"] == 3300
    assert sbin["instrument"] == "equity" and sbin["side"] == "short" and sbin["entry"] == 812.5
    assert sbin["expiry"] is None and sbin["option_type"] is None
    assert P.day_pnl(pos) == {"realized_rs": 3300.0, "unrealized_rs": 4725.0, "total_rs": 8025.0,
                              "open_positions": 2, "note": "gross of charges, as Dhan reports it"}


def test_funds_misspelling_and_holdings():
    f = P.normalise_funds(RAW["fundlimit"])
    assert f["available"] == 250000.5 and f["withdrawable"] == 200000
    assert P.normalise_funds({"availableBalance": 5})["available"] == 5
    h = P.normalise_holdings(RAW["holdings"])[0]
    assert h["value"] == 86000 and h["pnl"] == 3500 and h["pnl_pct"] == 4.24


def test_fetch_uses_only_get():
    calls = []
    d = P.fetch(client(calls))
    assert {m for m, _ in calls} == {"GET"}
    assert sorted(u.rsplit("/", 1)[-1] for _, u in calls) == ["fundlimit", "holdings", "positions", "trades"]
    assert len(d["trades"]) == 4


def test_contract_key_matches_dhan_and_journal_names():
    assert P.contract_key("NIFTY-Dec2026-26000-CE") == P.contract_key("NIFTY 22DEC26 26000 CE") == ("NIFTY", 26000.0, "CE")
    assert P.contract_key("BANKNIFTY-Dec2026-FUT") == ("BANKNIFTY", None, "FUT")
    assert P.contract_key("SBIN") == ("SBIN", None, "EQ")


# ---------------- hand-offs ----------------
def journal_rows():
    return [
        {"id": "j1", "status": "open", "opened_at": "2026-12-18T09:46:00+05:30", "underlying": "NIFTY",
         "instrument": "option", "contract": "NIFTY 22DEC26 26000 CE", "side": "long", "qty": "130",
         "entry": "120", "stop": "85", "target": "190", "risk_rs": "4550"},
        {"id": "j2", "status": "open", "opened_at": "2026-12-18T09:41:00+05:30", "underlying": "BANKNIFTY",
         "instrument": "future", "contract": "BANKNIFTY DEC FUT", "side": "long", "qty": "30",
         "entry": "59100", "stop": "58900", "target": "", "risk_rs": "6000"},
    ]


def test_exit_positions_take_stops_from_journal_and_previous():
    pos = P.normalise_positions(RAW["positions"])
    ex = P.to_exit_positions(pos, journal_rows())
    assert [e["id"] for e in ex] == ["j1", "dhan-3045"]
    assert ex[0]["stop"] == 85 and ex[0]["target"] == 190 and ex[0]["entry_time"] == "2026-12-18T09:46"
    assert ex[1].get("needs_stop") and ex[1]["side"] == "short"
    prev = [{"security_id": "40520", "stop": 110, "high_water": 160}]
    ex2 = P.to_exit_positions(pos, journal_rows(), prev)
    assert ex2[0]["stop"] == 110 and ex2[0]["high_water"] == 160


def test_reconcile_and_apply():
    pos = P.normalise_positions(RAW["positions"])
    trades = P.normalise_trades(RAW["trades"])
    rows = journal_rows()
    rec = P.reconcile(pos, trades, rows)
    assert rec["matched"][0]["journal_id"] == "j1"
    assert [u["contract"] for u in rec["unlogged"]] == ["SBIN"]
    assert "--tags sid:3045" in rec["unlogged"][0]["command"]
    c = rec["closed_at_broker"][0]
    assert c["journal_id"] == "j2" and c["exit"] == 59210.0  # (20*59200 + 10*59230) / 30
    assert not rec["in_sync"]
    done = P.apply_reconcile(rec, rows)
    assert done == ["j2"]
    assert rows[1]["status"] == "closed" and rows[1]["exit_reason"] == "broker" and float(rows[1]["net_pnl"]) > 0


def test_script_offline(tmp_path):
    jp = tmp_path / "journal.csv"
    J.save(journal_rows(), jp)
    script = ROOT / "skills" / "nse-portfolio" / "scripts" / "portfolio.py"
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}

    def run(*args):
        r = subprocess.run([sys.executable, "-I", str(script), *args, "--from-json", str(FIX), "--journal", str(jp)],
                           capture_output=True, text=True, env=env)
        assert r.returncode == 0, r.stderr
        return r.stdout

    s = json.loads(run("summary", "--json"))
    assert s["day_pnl"]["total_rs"] == 8025 and s["holdings"]["count"] == 1
    out = tmp_path / "positions.json"
    d = json.loads(run("positions", "--write-positions", str(out), "--json"))
    assert json.loads(out.read_text())[0]["stop"] == 85 and d["warnings"]
    rec = json.loads(run("reconcile", "--apply", "--json"))
    assert rec["closed_in_journal"] == ["j2"]
    assert {r["id"]: r["status"] for r in J.load(jp)} == {"j1": "open", "j2": "closed"}
    assert "Dhan portfolio" in run("summary")


def test_skills_path_finds_repo_skills():
    from nse_core.skills_path import skills_dir
    assert (skills_dir() / "nse-portfolio" / "SKILL.md").exists()


def test_stock_candles_load_master_on_demand(monkeypatch):
    """A stock universe (not fno) still finds Dhan ids: the master loads on first stock lookup."""
    from types import SimpleNamespace
    from nse_core import market as M
    calls = []
    monkeypatch.setattr(M, "dhan_client_or_none", lambda notes=None: object())
    monkeypatch.setattr(M, "ensure_master", lambda path=None, download=True: (calls.append(1) or
                        [{"SEM_EXM_EXCH_ID": "NSE", "SEM_SEGMENT": "E", "SEM_TRADING_SYMBOL": "SBIN",
                          "SEM_SMST_SECURITY_ID": "3045", "SEM_SERIES": "EQ", "SEM_INSTRUMENT_NAME": "EQUITY"}], "ok"))
    a = SimpleNamespace(no_dhan=False, scrip_master=None, data_dir=None, as_of=None, no_cache=True)
    src = M.source_from_args(a, need_master=False)
    assert src.master_rows is None and calls == []
    assert src._resolve("SBIN")[:2] == ("3045", "NSE_EQ")
    src._resolve("SBIN")
    assert calls == [1]  # loaded once


def test_exit_manager_handles_broker_position_without_stop(tmp_path):
    """A Dhan position with no stop (and no entry time) gets SET STOP instead of a crash."""
    pos = [{"id": "dhan-64101", "contract": "NIFTY-Dec2026-25950-CE", "instrument": "option", "side": "short",
            "qty": 65, "entry": 139.9, "security_id": "64101", "segment": "NSE_FNO", "intraday": False,
            "expiry": "2026-12-22", "needs_stop": True}]
    (tmp_path / "p.json").write_text(json.dumps(pos))
    (tmp_path / "q.json").write_text(json.dumps({"dhan-64101": 126.4}))
    script = ROOT / "skills" / "nse-exit-manager" / "scripts" / "check_exits.py"
    r = subprocess.run([sys.executable, "-I", str(script), "--positions", str(tmp_path / "p.json"), "--quotes",
                        str(tmp_path / "q.json"), "--now", "2026-12-21T11:00", "--json"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)[0]["action"] == "SET STOP"
