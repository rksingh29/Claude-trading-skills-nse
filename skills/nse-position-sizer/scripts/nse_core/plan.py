"""plan.json: one trade plan handed from skill to skill. No orders, ever.

Flow: nse-orb-scanner / nse-breakout-planner write a plan
      -> nse-intraday-time-machine adds "timemachine"
      -> nse-position-sizer (size.py plan) adds "size" and fills qty/lots
      -> nse-drawdown-circuit-breaker (check.py --plan) adds "risk_check"
      -> nse-trade-journal (journal.py add --plan) logs it and adds "journal_id"
      -> nse-exit-manager (check_exits.py --plan) manages it
Files live in ~/.nse-trading/plans/<id>.json; ~/.nse-trading/plan.json is the latest.
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from .timeutil import now_ist

SCHEMA = "nse-plan/1"
INSTRUMENTS = ("future", "option", "equity", "equity_intraday")


def home() -> Path:
    return Path(os.environ.get("NSE_TRADING_HOME", str(Path.home() / ".nse-trading")))


def latest_path() -> Path:
    return home() / "plan.json"


def new(symbol: str, instrument: str, side: str, entry: float, stop: float, target: float | None = None,
        created_by: str = "", **extra) -> dict:
    if instrument not in INSTRUMENTS:
        raise ValueError(f"instrument must be one of {INSTRUMENTS}")
    if side not in ("long", "short"):
        raise ValueError("side must be long or short")
    p = {"schema": SCHEMA, "id": now_ist().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4],
         "created_at": now_ist().isoformat(timespec="seconds"), "created_by": created_by,
         "date": now_ist().date().isoformat(), "symbol": symbol.upper(), "instrument": instrument, "side": side,
         "entry": float(entry), "stop": float(stop), "target": float(target) if target is not None else None,
         "square_off": "15:15", "history": [created_by] if created_by else []}
    p.update({k: v for k, v in extra.items() if v is not None})
    validate(p)
    return p


def validate(p: dict) -> dict:
    for k in ("schema", "symbol", "instrument", "side", "entry", "stop"):
        if p.get(k) in (None, ""):
            raise ValueError(f"plan is missing '{k}'")
    if p["schema"] != SCHEMA:
        raise ValueError(f"unknown plan schema {p['schema']}")
    long_ = p["side"] == "long"
    if (p["stop"] >= p["entry"]) if long_ else (p["stop"] <= p["entry"]):
        raise ValueError(f"stop {p['stop']} is on the wrong side of entry {p['entry']} for a {p['side']} plan")
    t = p.get("target")
    if t is not None and ((t <= p["entry"]) if long_ else (t >= p["entry"])):
        raise ValueError(f"target {t} is on the wrong side of entry {p['entry']}")
    if p["instrument"] == "option" and not p.get("option"):
        raise ValueError("an option plan needs 'option': {strike, option_type, expiry}")
    return p


def load(path: str | None = None) -> dict:
    pth = Path(path) if path else latest_path()
    if not pth.exists():
        raise FileNotFoundError(f"no plan at {pth}; create one with nse-orb-scanner or nse-breakout-planner (--write-plan)")
    return validate(json.loads(pth.read_text()))


def save(p: dict, path: str | None = None) -> Path:
    validate(p)
    out = Path(path) if path else home() / "plans" / f"{p['id']}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(p, indent=2, default=str)
    out.write_text(text)
    lp = latest_path()
    lp.parent.mkdir(parents=True, exist_ok=True)
    lp.write_text(text)
    return out


def add_section(p: dict, name: str, data: dict, by: str) -> dict:
    p[name] = data
    p.setdefault("history", []).append(by)
    return p


def risk_per_unit(p: dict) -> float:
    return abs(p["entry"] - p["stop"])


def r_multiple(p: dict, price: float) -> float:
    r = risk_per_unit(p)
    sgn = 1 if p["side"] == "long" else -1
    return sgn * (price - p["entry"]) / r if r else 0.0
