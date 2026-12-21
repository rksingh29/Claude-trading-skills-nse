"""Option buying from an index signal: strike, expiry, premium stop/target, then sizer and exit manager."""
import json
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/nse-options-strategy-advisor/scripts"))
from tests.test_skills import FIX, run  # noqa: E402


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("NSE_TRADING_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def chain_csv(tmp_path):
    from nse_core import io
    from nse_core.dhan_client import chain_to_rows
    p = tmp_path / "nifty.csv"
    io.save_chain(p, chain_to_rows(json.loads((FIX / "dhan_chain.json").read_text()), "2026-12-22"))
    return p


def index_plan(side="long", entry=26010, stop=25960, target=26110):
    from nse_core import plan as PL
    p = PL.new("NIFTY", "future", side, entry, stop, target, created_by="nse-orb-scanner", setup="orb-15",
               lot_size=65, entry_time="09:50", time_machine={"verdict": "FAVOURABLE"})
    PL.save(p)
    return p


def test_long_signal_buys_atm_call_with_premium_levels(home, chain_csv):
    src = index_plan()
    out = json.loads(run("nse-options-strategy-advisor", "option_plan.py", "--from-plan", "--chain", chain_csv,
                         "--json", env={"NSE_TRADING_HOME": str(home)}))
    assert out["buy"] == "CE" and out["strike"] == 26000 and out["contract"] == "NIFTY 22DEC26 26000 CE"
    assert out["stop"] < out["entry"] < out["target"]
    p = json.loads((home / "plan.json").read_text())
    assert p["instrument"] == "option" and p["side"] == "long" and p["source_plan"] == src["id"]
    assert p["option"]["option_type"] == "CE" and p["security_id"] and p["time_machine"]["verdict"] == "FAVOURABLE"
    # spot 26012.4, index stop 25960 -> 52.4 points against at delta ~0.5
    assert 20 < out["entry"] - out["stop"] < 35
    # the sizer and the exit manager take the option plan as it is
    sz = json.loads(run("nse-position-sizer", "size.py", "plan", "--capital", 500000, "--risk-pct", 1, "--json",
                        env={"NSE_TRADING_HOME": str(home)}))
    assert sz["mode"] == "plan:option-buy" and sz["recommended_lots"] >= 1
    ex = json.loads(run("nse-exit-manager", "check_exits.py", "--plan", "--ltp", out["stop"] - 1,
                        "--now", "2026-12-21T10:30", "--json", env={"NSE_TRADING_HOME": str(home)}))
    assert ex[0]["action"] == "EXIT" and "stop" in ex[0]["reason"]


def test_short_signal_buys_put_and_itm_steps(home, chain_csv):
    index_plan("short", 26010, 26060, 25910)
    out = json.loads(run("nse-options-strategy-advisor", "option_plan.py", "--from-plan", "--chain", chain_csv,
                         "--strike", "itm1", "--dry-run", "--json", env={"NSE_TRADING_HOME": str(home)}))
    assert out["buy"] == "PE" and out["strike"] == 26050  # ITM put is a higher strike
    assert "plan_written" not in out


def test_refuses_when_spot_is_past_the_stop(home, chain_csv):
    import option_plan as OP
    from nse_core import io
    p = index_plan(stop=26020, entry=26040, target=26140)
    with pytest.raises(SystemExit, match="past the index stop"):
        OP.build(p, io.load_chain(chain_csv))


def test_premium_stop_capped_and_expiry_choice(chain_csv):
    import option_plan as OP
    from nse_core import io
    from nse_core import plan as PL
    p = PL.new("NIFTY", "future", "long", 26010, 25700, 26300, created_by="t")
    r = OP.build(p, io.load_chain(chain_csv), max_loss_pct=30)
    s = r["summary"]
    assert s["stop"] == pytest.approx(s["entry"] * 0.7, abs=0.05) and "capped" in s["stop_note"]
    exps = ["2026-12-22", "2026-12-29"]
    assert OP.pick_expiry(exps, "auto", date(2026, 12, 22)) == "2026-12-29"
    assert OP.pick_expiry(exps, "auto", date(2026, 12, 21)) == "2026-12-22"
    assert OP.pick_expiry(exps, "next", date(2026, 12, 21)) == "2026-12-29"


def test_sell_is_intraday_naked_short(home, chain_csv):
    index_plan()
    out = json.loads(run("nse-options-strategy-advisor", "option_plan.py", "--from-plan", "--chain", chain_csv,
                         "--mode", "sell", "--json", env={"NSE_TRADING_HOME": str(home)}))
    assert out["mode"] == "sell" and out["sell"] == "PE" and out["strike"] == 25950  # otm1 put below spot
    assert out["target"] < out["entry"] < out["stop"]
    p = json.loads((home / "plan.json").read_text())
    assert p["side"] == "short" and p["intraday"] is True
    sz = json.loads(run("nse-position-sizer", "size.py", "plan", "--capital", 1000000, "--risk-pct", 1, "--json",
                        env={"NSE_TRADING_HOME": str(home)}))
    assert sz["mode"] == "plan:option-sell" and "estimated" in sz["note"]
    ex = json.loads(run("nse-exit-manager", "check_exits.py", "--plan", "--ltp", out["entry"] - 1,
                        "--now", "2026-12-21T15:16", "--json", env={"NSE_TRADING_HOME": str(home)}))
    assert ex[0]["action"] == "EXIT" and "square-off" in ex[0]["reason"]


def test_spread_is_hedged_and_held_overnight(home, chain_csv):
    index_plan()
    out = json.loads(run("nse-options-strategy-advisor", "option_plan.py", "--from-plan", "--chain", chain_csv,
                         "--mode", "spread", "--wing", 2, "--json", env={"NSE_TRADING_HOME": str(home)}))
    sell, buy = out["legs"]
    assert (sell["action"], buy["action"]) == ("SELL", "BUY") and buy["strike"] == sell["strike"] - 100
    assert out["entry"] == pytest.approx(sell["price"] - buy["price"], abs=0.01)
    assert out["stop"] <= out["width"] and out["max_loss_per_lot_rs"] > 0
    p = json.loads((home / "plan.json").read_text())
    assert p["intraday"] is False and p["legs"][0]["security_id"]
    sz = json.loads(run("nse-position-sizer", "size.py", "plan", "--capital", 1000000, "--risk-pct", 1, "--json",
                        env={"NSE_TRADING_HOME": str(home)}))
    assert sz["mode"] == "plan:spread-sell" and sz["recommended_lots"] >= 1
    env = {"NSE_TRADING_HOME": str(home)}
    late = json.loads(run("nse-exit-manager", "check_exits.py", "--plan", "--ltp", out["entry"], "--now",
                          "2026-12-21T15:20", "--json", env=env))
    assert late[0]["action"] != "EXIT"  # not squared off at 15:15
    exp = json.loads(run("nse-exit-manager", "check_exits.py", "--plan", "--ltp", out["entry"], "--now",
                         "2026-12-22T14:35", "--json", env=env))
    assert exp[0]["action"] == "EXIT" and "spread" in exp[0]["reason"]


def test_spread_net_price_from_legs():
    sys.path.insert(0, str(ROOT / "skills/nse-exit-manager/scripts"))
    import check_exits as CE
    pos = {"legs": [{"action": "SELL", "security_id": "1"}, {"action": "BUY", "security_id": "2"}]}
    assert CE.net_price(pos, {("NSE_FNO", "1"): 80.0, ("NSE_FNO", "2"): 30.5}) == 49.5
    assert CE.net_price(pos, {("NSE_FNO", "1"): 80.0}) is None


def test_spot_invalidation_follows_the_signal_not_the_option_side():
    sys.path.insert(0, str(ROOT / "skills/nse-exit-manager/scripts"))
    import check_exits as CE
    p = {"id": "x", "symbol": "NIFTY", "instrument": "option", "side": "short", "entry": 80, "stop": 120,
         "option": {"expiry": "2026-12-22", "strike": 25950, "option_type": "PE"},
         "underlying_levels": {"stop": 25960, "signal_side": "long"}}
    assert CE.position_from_plan(p)["spot_invalidation"] == {"below": 25960}


def test_sensex_option_plan_is_on_bse(chain_csv):
    import option_plan as OP
    from nse_core import io
    from nse_core import plan as PL
    ch = io.load_chain(chain_csv)
    ch["spot"] = 84012.0
    for r in ch["rows"]:
        r["strike"] += 58000
    p = PL.new("SENSEX", "future", "long", 84010, 83900, 84250, created_by="t")
    q = OP.build(p, ch)["plan"]
    assert q["segment"] == "BSE_FNO" and q["lot_size"] == 20 and q["contract"].startswith("SENSEX ")
    sys.path.insert(0, str(ROOT / "skills/nse-exit-manager/scripts"))
    import check_exits as CE
    assert CE.position_from_plan(q)["segment"] == "BSE_FNO"
