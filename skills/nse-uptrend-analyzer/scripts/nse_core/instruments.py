"""Resolve NSE symbols to Dhan security ids using Dhan's instrument master.

Download once (it changes daily for F&O contracts):
  https://images.dhan.co/api-data/api-scrip-master.csv
and pass --scrip-master PATH, or keep it at ~/.nse-trading/api-scrip-master.csv.
Indices resolve without the file through contracts.INDEX_SPECS.
"""
from __future__ import annotations

import csv
import os
import urllib.request
from pathlib import Path

from . import contracts

MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master.csv"
DEFAULT_PATH = Path.home() / ".nse-trading" / "api-scrip-master.csv"

COL = {
    "exch": ["SEM_EXM_EXCH_ID", "EXCH_ID"],
    "segment": ["SEM_SEGMENT", "SEGMENT"],
    "sid": ["SEM_SMST_SECURITY_ID", "SECURITY_ID"],
    "instrument": ["SEM_INSTRUMENT_NAME", "INSTRUMENT"],
    "symbol": ["SEM_TRADING_SYMBOL", "TRADING_SYMBOL"],
    "custom": ["SEM_CUSTOM_SYMBOL", "DISPLAY_NAME"],
    "lot": ["SEM_LOT_UNITS", "LOT_SIZE"],
    "expiry": ["SEM_EXPIRY_DATE", "SM_EXPIRY_DATE"],
    "strike": ["SEM_STRIKE_PRICE", "STRIKE_PRICE"],
    "opt": ["SEM_OPTION_TYPE", "OPTION_TYPE"],
    "underlying": ["SM_SYMBOL_NAME", "UNDERLYING_SYMBOL"],
}


def _get(row: dict, key: str):
    for c in COL[key]:
        if c in row:
            return row[c]
    return None


def master_path(path: str | None = None) -> Path:
    return Path(path or os.environ.get("DHAN_SCRIP_MASTER", str(DEFAULT_PATH)))


def download_master(path: str | None = None) -> Path:
    p = master_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(MASTER_URL, timeout=60) as r:
        p.write_bytes(r.read())
    return p


def load_master(path: str | None = None) -> list[dict]:
    p = master_path(path)
    if not p.exists():
        raise FileNotFoundError(
            f"Dhan instrument master not found at {p}. Download {MASTER_URL} there "
            "or pass --scrip-master.")
    with open(p, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def resolve_equity(symbol: str, rows: list[dict]) -> dict:
    sym = symbol.upper().replace(".NS", "")
    for r in rows:
        if (_get(r, "exch") == "NSE" and _get(r, "segment") in ("E", "EQ")
                and (_get(r, "symbol") or "").upper() == sym
                and (_get(r, "instrument") or "").upper() in ("EQUITY", "ES")):
            return {"security_id": _get(r, "sid"), "segment": "NSE_EQ", "instrument": "EQUITY",
                    "symbol": sym, "lot_size": 1}
    raise KeyError(f"NSE equity {symbol} not in instrument master")


def resolve_index(symbol: str) -> dict:
    s = contracts.spec(symbol)
    return {"security_id": s.security_id, "segment": "IDX_I", "instrument": "INDEX",
            "symbol": s.symbol, "lot_size": s.lot_size, "exchange": s.exchange}


def resolve(symbol: str, rows: list[dict] | None = None) -> dict:
    try:
        return resolve_index(symbol)
    except KeyError:
        if rows is None:
            rows = load_master()
        return resolve_equity(symbol, rows)


def fno_lot_size(underlying: str, rows: list[dict]) -> int | None:
    """Lot size of the nearest F&O contract for an underlying, from the master."""
    u = underlying.upper()
    best = None
    for r in rows:
        if (_get(r, "exch") == "NSE" and _get(r, "segment") in ("D", "FNO")
                and ((_get(r, "underlying") or "").upper() == u
                     or (_get(r, "symbol") or "").upper().startswith(u + "-"))):
            try:
                lot = int(float(_get(r, "lot") or 0))
            except ValueError:
                continue
            exp = _get(r, "expiry") or ""
            if lot and (best is None or exp < best[0]):
                best = (exp, lot)
    return best[1] if best else None
