"""Order flow: book imbalance, bar-based volume delta, VWAP, OI, and the verdict."""
import json

from nse_core import orderflow as OF
from tests.test_skills import run

QUOTE = {"buy_quantity": 180000, "sell_quantity": 120000, "volume": 900000, "oi": 1200000,
         "depth": {"buy": [{"price": 26100.0, "quantity": 1300, "orders": 9}, {"price": 26099.5, "quantity": 900}],
                   "sell": [{"price": 26100.5, "quantity": 650, "orders": 4}, {"price": 26101.0, "quantity": 700}]}}


def bars(up=True, n=20, oi_up=True):
    out, px, oi = [], 26000.0, 1_000_000
    for i in range(n):
        o = px
        c = px + (4 if up else -4)
        h, l = (c + 0.5, o - 0.5) if up else (o + 0.5, c - 0.5)
        oi += 2000 if oi_up else -2000
        out.append({"datetime": f"2026-12-21T09:{30 + i}:00+05:30", "open": o, "high": h, "low": l, "close": c,
                    "volume": 10000, "oi": oi})
        px = c
    return out


def test_book_imbalance_and_spread():
    b = OF.book(QUOTE)
    assert b["queue_imbalance"] == 0.2 and b["spread"] == 0.5 and b["depth5_imbalance"] > 0


def test_rising_bars_confirm_long_and_oppose_short():
    fl = OF.bar_delta(bars(True), 15)
    assert fl["delta_ratio"] >= 0.8 and fl["vs_vwap"] == "above" and fl["oi_read"] == "Long build-up"
    assert OF.verdict("long", OF.book(QUOTE), fl)["verdict"] == "CONFIRMS"
    v = OF.verdict("short", OF.book(QUOTE), fl)
    assert v["verdict"] == "AGAINST" and any("against" in w for w in v["why"])


def test_short_covering_rally_is_weaker():
    fl = OF.bar_delta(bars(True, oi_up=False), 15)
    assert fl["oi_read"] == "Short covering"
    v = OF.verdict("long", {}, fl)
    assert v["score"] == 2 and v["verdict"] == "CONFIRMS"
    v = OF.verdict("long", {"queue_imbalance": -0.4}, {"delta_ratio": 0.05, "oi_read": "Short covering"})
    assert v["verdict"] == "NEUTRAL"


def test_script_offline_and_plan_section(tmp_path):
    from nse_core import plan as PL
    import csv
    f = tmp_path / "bars.csv"
    with f.open("w", newline="") as fh:
        w = csv.DictWriter(fh, ["datetime", "open", "high", "low", "close", "volume", "oi"])
        w.writeheader(); w.writerows(bars(False))
    q = tmp_path / "q.json"
    q.write_text(json.dumps(QUOTE))
    out = json.loads(run("nse-order-flow", "order_flow.py", "--quote", q, "--bars", f, "--side", "short", "--json"))
    assert out["verdict"] == "CONFIRMS" and out["flow"]["oi_read"] == "Short build-up"
