import json
from datetime import date, datetime

import pytest

from nse_core import charges, contracts, greeks, io, journal
from nse_core.dhan_client import DhanAuthError, DhanClient, DhanError, candles_to_rows, chain_to_rows
from nse_core.timeutil import IST

FIX = __import__("pathlib").Path(__file__).parent / "fixtures"


# ---------------- contracts ----------------
def test_lot_sizes_2026():
    assert contracts.spec("NIFTY").lot_size == 65
    assert contracts.spec("bank nifty").lot_size == 30
    assert contracts.spec("FINNIFTY").lot_size == 60
    assert contracts.spec("MIDCPNIFTY").lot_size == 120
    assert contracts.spec("SENSEX").lot_size == 20


def test_lot_override(monkeypatch):
    monkeypatch.setenv("NSE_LOT_SIZES", json.dumps({"NIFTY": 75}))
    assert contracts.spec("NIFTY").lot_size == 75


def test_nifty_weekly_tuesday_with_holidays():
    hol = {date(2026, 11, 10), date(2026, 11, 24)}
    got = contracts.upcoming_expiries("NIFTY", date(2026, 11, 2), 4, hol)
    assert got == [date(2026, 11, 3), date(2026, 11, 9), date(2026, 11, 17), date(2026, 11, 23)]


def test_banknifty_monthly_only():
    hol = {date(2026, 11, 24)}
    got = contracts.upcoming_expiries("BANKNIFTY", date(2026, 11, 2), 2, hol)
    assert got == [date(2026, 11, 23), date(2026, 12, 29)]


def test_sensex_thursday():
    assert contracts.upcoming_expiries("SENSEX", date(2026, 12, 20), 1) == [date(2026, 12, 24)]


def test_atm():
    assert contracts.atm_strike(26012, "NIFTY") == 26000
    assert contracts.atm_strike(59160, "BANKNIFTY") == 59200


# ---------------- charges ----------------
def test_option_round_trip_stt_only_on_sell():
    r = charges.ChargeRates(brokerage_per_order=20, brokerage_pct_cap=None)
    c = charges.option_round_trip(100, 120, 65, r)
    assert c["stt"] == pytest.approx(0.0015 * 120 * 65, abs=0.01)
    assert c["stamp"] == pytest.approx(0.00003 * 100 * 65, abs=0.01)
    assert c["brokerage"] == 40
    turnover = (100 + 120) * 65
    exp_gst = 0.18 * (40 + 0.0003553 * turnover + 0.000001 * turnover)
    assert c["gst"] == pytest.approx(exp_gst, abs=0.02)
    assert c["total"] == pytest.approx(sum(v for k, v in c.items() if k != "total"), abs=0.02)


def test_future_stt_sell_side():
    c = charges.future_round_trip(26000, 26100, 65)
    assert c["stt"] == pytest.approx(0.0005 * 26100 * 65, abs=0.01)


def test_brokerage_pct_cap_on_small_premium():
    c = charges.option_round_trip(2, 3, 65)   # tiny turnover -> 0.03% cap applies
    assert c["brokerage"] < 1


def test_short_side_dispatch():
    c = charges.round_trip("option", 150, 100, 65, side="short")
    assert c["stt"] == pytest.approx(0.0015 * 150 * 65, abs=0.01)  # sold at 150


def test_rate_overrides(monkeypatch):
    monkeypatch.setenv("NSE_CHARGES", json.dumps({"brokerage_per_order": 0}))
    assert charges.load_rates().brokerage_per_order == 0


# ---------------- greeks ----------------
def test_put_call_parity_and_iv_roundtrip():
    S, K, T, s, r = 26000, 26000, 7 / 365, 0.12, 0.06
    c = greeks.bs_price(S, K, T, s, r, opt="CE")
    p = greeks.bs_price(S, K, T, s, r, opt="PE")
    import math
    assert c - p == pytest.approx(S - K * math.exp(-r * T), abs=1e-6)
    assert greeks.implied_vol(c, S, K, T, r, opt="CE") == pytest.approx(0.12, abs=1e-4)


def test_greeks_signs():
    g = greeks.bs_greeks(26000, 26200, 5 / 365, 0.13, 0.06, opt="PE")
    assert -1 < g["delta"] < 0 and g["gamma"] > 0 and g["theta"] < 0 and g["vega"] > 0


def test_years_to_expiry_minimum():
    now = datetime(2026, 12, 22, 15, 29, 30, tzinfo=IST)
    assert greeks.years_to_expiry("2026-12-22", now) > 0


# ---------------- dhan normalisers / client ----------------
def test_candles_to_rows():
    data = json.loads((FIX / "dhan_daily.json").read_text())
    rows = candles_to_rows(data)
    assert len(rows) == 3 and rows[0]["close"] == 25960.5
    assert rows[0]["datetime"].endswith("+05:30")


def test_chain_to_rows_and_iv_fraction():
    data = json.loads((FIX / "dhan_chain.json").read_text())
    ch = chain_to_rows(data, "2026-12-22")
    assert ch["spot"] == 26012.4
    ce = [r for r in ch["rows"] if r["strike"] == 26000 and r["option_type"] == "CE"][0]
    assert ce["iv"] == pytest.approx(0.118) and ce["delta"] == pytest.approx(0.52)


def test_client_payload_headers_and_auth_error(monkeypatch):
    monkeypatch.delenv("DHAN_CLIENT_ID", raising=False)
    monkeypatch.delenv("DHAN_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("DHAN_ENV_FILE", "/nonexistent")
    with pytest.raises(DhanAuthError):
        DhanClient()
    seen = {}

    def fake(url, headers, body):
        seen.update(url=url, headers=headers, body=json.loads(body))
        return 200, (FIX / "dhan_expiry.json").read_bytes()
    c = DhanClient("1000", "tok", transport=fake)
    assert c.expiry_list(13) == ["2026-12-22", "2026-12-29"]
    assert seen["url"].endswith("/v2/optionchain/expirylist")
    assert seen["headers"]["access-token"] == "tok" and seen["headers"]["client-id"] == "1000"
    assert seen["body"] == {"UnderlyingScrip": 13, "UnderlyingSeg": "IDX_I", "dhanClientId": "1000"}


def test_client_errors():
    c = DhanClient("1", "t", transport=lambda *a: (401, b'{"errorCode":"DH-901","errorMessage":"Invalid token"}'))
    with pytest.raises(DhanAuthError):
        c.expiry_list(13)
    c = DhanClient("1", "t", transport=lambda *a: (400, b'{"errorCode":"DH-905","errorMessage":"bad"}'))
    with pytest.raises(DhanError):
        c.daily(13, "IDX_I", "INDEX", "2026-01-01", "2026-02-01")


# ---------------- io / journal ----------------
def test_chain_csv_roundtrip(tmp_path):
    data = json.loads((FIX / "dhan_chain.json").read_text())
    ch = chain_to_rows(data, "2026-12-22")
    p = tmp_path / "c.csv"
    io.save_chain(p, ch)
    back = io.load_chain(p)
    assert back["spot"] == ch["spot"] and len(back["rows"]) == len(ch["rows"])


def test_journal_settle_long_option():
    row = {"qty": "65", "entry": "100", "stop": "80", "side": "long", "instrument": "option"}
    journal.settle(row, 130)
    assert row["gross_pnl"] == 1950 and row["net_pnl"] < 1950
    assert row["risk_rs"] == 1300 and 1.3 < row["r_multiple"] < 1.5
