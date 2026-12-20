"""Trade journal store shared by the journal, circuit-breaker and backtest skills.

One CSV, one row per trade. Default location ~/.nse-trading/journal.csv,
override with --journal or $NSE_JOURNAL.
"""
from __future__ import annotations

import csv
import os
import uuid
from datetime import datetime
from pathlib import Path

from . import charges as ch
from .timeutil import IST

COLUMNS = ["id", "status", "opened_at", "closed_at", "underlying", "instrument", "contract",
           "side", "qty", "entry", "stop", "target", "exit", "exit_reason", "setup", "thesis",
           "gross_pnl", "charges", "net_pnl", "risk_rs", "r_multiple", "mae", "mfe", "tags", "notes"]


def journal_path(path: str | None = None) -> Path:
    return Path(path or os.environ.get("NSE_JOURNAL") or Path.home() / ".nse-trading" / "journal.csv")


def load(path: str | None = None) -> list[dict]:
    p = journal_path(path)
    if not p.exists():
        return []
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def save(rows: list[dict], path: str | None = None) -> Path:
    p = journal_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in COLUMNS})
    tmp.replace(p)
    return p


def new_id() -> str:
    return datetime.now(IST).strftime("%Y%m%d") + "-" + uuid.uuid4().hex[:6]


def fnum(v, default=None):
    try:
        return float(v) if v not in (None, "") else default
    except (TypeError, ValueError):
        return default


def settle(row: dict, exit_price: float, rates: ch.ChargeRates | None = None) -> dict:
    """Fill P&L, charges and R-multiple for a closed trade (mutates and returns row)."""
    qty = int(float(row["qty"]))
    entry = float(row["entry"])
    sign = 1 if row.get("side", "long") == "long" else -1
    gross = sign * (exit_price - entry) * qty
    kind = row.get("instrument", "option")
    cost = ch.round_trip(kind, entry, exit_price, qty, row.get("side", "long"), rates)["total"]
    row["exit"] = exit_price
    row["gross_pnl"] = round(gross, 2)
    row["charges"] = cost
    row["net_pnl"] = round(gross - cost, 2)
    stop = fnum(row.get("stop"))
    risk = fnum(row.get("risk_rs"))
    if not risk and stop is not None:
        risk = abs(entry - stop) * qty
        row["risk_rs"] = round(risk, 2)
    row["r_multiple"] = round(row["net_pnl"] / risk, 2) if risk else ""
    return row


def closed(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("status") == "closed" and r.get("net_pnl") not in (None, "")]
