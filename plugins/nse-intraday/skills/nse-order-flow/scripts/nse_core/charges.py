"""Indian F&O and equity trading charges.

Statutory rates effective 1 April 2026 (Finance Act 2026 STT change):
  STT options: 0.15% of premium on the sell side; 0.15% of intrinsic value
               for exercised (ITM at expiry) long options.
  STT futures: 0.05% on the sell side.
  Stamp duty:  buy side only; options 0.003% of premium, futures 0.002%.
  SEBI fee:    Rs 10 per crore (0.0001%) of turnover / premium.
  GST:         18% on brokerage + exchange txn charges + SEBI fee.
Exchange transaction charges change by circular; defaults below are the
NSE rates in use in 2026 and can be overridden with $NSE_CHARGES (JSON) or
~/.nse-trading/charges.json. Brokerage defaults to a flat Rs 20 per
executed order (Dhan's F&O plan); set brokerage_per_order to your plan.

Every function returns a breakdown dict so reports can show the arithmetic.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, replace
from pathlib import Path

CHARGES_AS_OF = "2026-04-01 (Finance Act 2026 STT); exchange fees per 2026 NSE schedule"


@dataclass(frozen=True)
class ChargeRates:
    stt_option_sell: float = 0.0015
    stt_option_exercise: float = 0.0015
    stt_future_sell: float = 0.0005
    stt_equity_delivery: float = 0.001      # both sides
    stt_equity_intraday_sell: float = 0.00025
    nse_txn_option: float = 0.0003553       # on premium
    nse_txn_future: float = 0.0000173
    nse_txn_equity: float = 0.0000297
    sebi_fee: float = 0.000001
    stamp_option_buy: float = 0.00003
    stamp_future_buy: float = 0.00002
    stamp_equity_delivery_buy: float = 0.00015
    stamp_equity_intraday_buy: float = 0.00003
    gst: float = 0.18
    brokerage_per_order: float = 20.0
    brokerage_pct_cap: float | None = 0.0003  # Dhan: Rs 20 or 0.03%, whichever lower
    brokerage_delivery: float = 0.0


def load_rates(path: str | None = None, **overrides) -> ChargeRates:
    rates = ChargeRates()
    data: dict = {}
    raw = os.environ.get("NSE_CHARGES")
    if raw:
        data.update(json.loads(raw))
    for p in [path, str(Path.home() / ".nse-trading" / "charges.json")]:
        if p and Path(p).exists():
            data.update(json.loads(Path(p).read_text()))
            break
    data.update({k: v for k, v in overrides.items() if v is not None})
    valid = {k: v for k, v in data.items() if k in ChargeRates.__dataclass_fields__}
    return replace(rates, **valid)


def _brokerage(turnover: float, orders: int, r: ChargeRates, delivery: bool = False) -> float:
    if delivery:
        return r.brokerage_delivery * orders
    per = r.brokerage_per_order
    if r.brokerage_pct_cap is not None and orders:
        per = min(per, r.brokerage_pct_cap * turnover / orders)
    return per * orders


def _finish(parts: dict, r: ChargeRates) -> dict:
    gst = r.gst * (parts["brokerage"] + parts["exchange_txn"] + parts["sebi_fee"])
    parts["gst"] = gst
    parts = {k: round(v, 2) for k, v in parts.items()}
    parts["total"] = round(sum(parts.values()), 2)
    return parts


def option_round_trip(buy_premium: float, sell_premium: float, qty: int,
                      r: ChargeRates | None = None, orders: int = 2,
                      exercised_intrinsic: float = 0.0) -> dict:
    """Charges for one buy + one sell of `qty` option units (any order).

    exercised_intrinsic: if a long option is held to expiry ITM instead of
    sold, pass its intrinsic value per unit and sell_premium=0.
    """
    r = r or ChargeRates()
    buy_val, sell_val = buy_premium * qty, sell_premium * qty
    turnover = buy_val + sell_val
    parts = {
        "brokerage": _brokerage(turnover, orders, r),
        "stt": r.stt_option_sell * sell_val + r.stt_option_exercise * exercised_intrinsic * qty,
        "exchange_txn": r.nse_txn_option * turnover,
        "sebi_fee": r.sebi_fee * turnover,
        "stamp": r.stamp_option_buy * buy_val,
    }
    return _finish(parts, r)


def future_round_trip(buy_price: float, sell_price: float, qty: int,
                      r: ChargeRates | None = None, orders: int = 2) -> dict:
    r = r or ChargeRates()
    buy_val, sell_val = buy_price * qty, sell_price * qty
    turnover = buy_val + sell_val
    parts = {
        "brokerage": _brokerage(turnover, orders, r),
        "stt": r.stt_future_sell * sell_val,
        "exchange_txn": r.nse_txn_future * turnover,
        "sebi_fee": r.sebi_fee * turnover,
        "stamp": r.stamp_future_buy * buy_val,
    }
    return _finish(parts, r)


def equity_round_trip(buy_price: float, sell_price: float, qty: int,
                      delivery: bool = True, r: ChargeRates | None = None, orders: int = 2) -> dict:
    r = r or ChargeRates()
    buy_val, sell_val = buy_price * qty, sell_price * qty
    turnover = buy_val + sell_val
    stt = (r.stt_equity_delivery * turnover) if delivery else r.stt_equity_intraday_sell * sell_val
    stamp = (r.stamp_equity_delivery_buy if delivery else r.stamp_equity_intraday_buy) * buy_val
    parts = {
        "brokerage": _brokerage(turnover, orders, r, delivery=delivery),
        "stt": stt,
        "exchange_txn": r.nse_txn_equity * turnover,
        "sebi_fee": r.sebi_fee * turnover,
        "stamp": stamp,
    }
    return _finish(parts, r)


def round_trip(kind: str, entry: float, exit_: float, qty: int, side: str = "long",
               r: ChargeRates | None = None, **kw) -> dict:
    """Dispatch by instrument kind: option | future | equity | equity_intraday."""
    buy, sell = (entry, exit_) if side == "long" else (exit_, entry)
    if kind == "option":
        return option_round_trip(buy, sell, qty, r, **kw)
    if kind == "future":
        return future_round_trip(buy, sell, qty, r, **kw)
    if kind == "equity":
        return equity_round_trip(buy, sell, qty, True, r, **kw)
    if kind == "equity_intraday":
        return equity_round_trip(buy, sell, qty, False, r, **kw)
    raise ValueError(f"unknown kind {kind}")


def rates_dict(r: ChargeRates | None = None) -> dict:
    return {"as_of": CHARGES_AS_OF, **asdict(r or ChargeRates())}
