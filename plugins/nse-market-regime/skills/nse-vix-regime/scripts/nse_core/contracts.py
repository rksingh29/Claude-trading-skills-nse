"""NSE/BSE index derivative contract specs and expiry rules.

Values are as of the January 2026 lot-size revision (NSE circular
NSE/FAOP/70616) and the September 2025 expiry-day change. Lot sizes are
revised by the exchange periodically: when Dhan is reachable, prefer the
lot size in the Dhan instrument master (SEM_LOT_UNITS) over these defaults.
"""
from __future__ import annotations

import calendar
import json
import os
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable

SPECS_AS_OF = "2026-01 (NSE/FAOP/70616)"


@dataclass(frozen=True)
class IndexSpec:
    symbol: str
    exchange: str          # NSE or BSE
    security_id: int       # Dhan underlying security id (segment IDX_I)
    lot_size: int
    strike_step: int       # typical strike interval near ATM
    weekly: bool           # weekly expiries offered
    expiry_weekday: int    # 0=Mon ... 3=Thu


INDEX_SPECS: dict[str, IndexSpec] = {
    "NIFTY": IndexSpec("NIFTY", "NSE", 13, 65, 50, True, 1),
    "BANKNIFTY": IndexSpec("BANKNIFTY", "NSE", 25, 30, 100, False, 1),
    "FINNIFTY": IndexSpec("FINNIFTY", "NSE", 27, 60, 50, False, 1),
    "MIDCPNIFTY": IndexSpec("MIDCPNIFTY", "NSE", 442, 120, 25, False, 1),
    "SENSEX": IndexSpec("SENSEX", "BSE", 51, 20, 100, True, 3),
}

ALIASES = {
    "NIFTY50": "NIFTY", "NIFTY 50": "NIFTY", "NIFTY_50": "NIFTY",
    "BANK NIFTY": "BANKNIFTY", "NIFTY BANK": "BANKNIFTY", "BANKNIFTY": "BANKNIFTY",
    "FIN NIFTY": "FINNIFTY", "NIFTY FIN SERVICE": "FINNIFTY",
    "MIDCAP NIFTY": "MIDCPNIFTY", "NIFTY MID SELECT": "MIDCPNIFTY",
}


def spec(symbol: str) -> IndexSpec:
    key = symbol.strip().upper()
    key = ALIASES.get(key, key)
    if key not in INDEX_SPECS:
        raise KeyError(f"Unknown index '{symbol}'. Known: {', '.join(INDEX_SPECS)}")
    s = INDEX_SPECS[key]
    override = _lot_overrides().get(key)
    if override:
        s = IndexSpec(**{**s.__dict__, "lot_size": int(override)})
    return s


def _lot_overrides() -> dict:
    """Optional overrides from $NSE_LOT_SIZES (JSON) or ~/.nse-trading/lot_sizes.json."""
    raw = os.environ.get("NSE_LOT_SIZES")
    if raw:
        try:
            return {k.upper(): v for k, v in json.loads(raw).items()}
        except ValueError:
            pass
    p = Path.home() / ".nse-trading" / "lot_sizes.json"
    if p.exists():
        try:
            return {k.upper(): v for k, v in json.loads(p.read_text()).items()}
        except ValueError:
            pass
    return {}


def load_holidays(path: str | None = None) -> set[date]:
    """Trading holidays from a file (one YYYY-MM-DD per line, # comments).

    Looks at `path`, then $NSE_HOLIDAYS_FILE, then ~/.nse-trading/holidays.txt.
    Returns an empty set if none found (expiries then ignore holidays, and the
    caller should say so).
    """
    candidates = [path, os.environ.get("NSE_HOLIDAYS_FILE"),
                  str(Path.home() / ".nse-trading" / "holidays.txt")]
    for c in candidates:
        if c and Path(c).exists():
            out = set()
            for line in Path(c).read_text().splitlines():
                line = line.split("#")[0].strip()
                if line:
                    out.add(date.fromisoformat(line[:10]))
            return out
    return set()


def previous_trading_day(d: date, holidays: Iterable[date] = ()) -> date:
    hol = set(holidays)
    while d.weekday() >= 5 or d in hol:
        d -= timedelta(days=1)
    return d


def next_trading_day(d: date, holidays: Iterable[date] = ()) -> date:
    hol = set(holidays)
    d += timedelta(days=1)
    while d.weekday() >= 5 or d in hol:
        d += timedelta(days=1)
    return d


def last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    last = date(year, month, calendar.monthrange(year, month)[1])
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def monthly_expiry(symbol: str, year: int, month: int, holidays: Iterable[date] = ()) -> date:
    s = spec(symbol)
    return previous_trading_day(last_weekday_of_month(year, month, s.expiry_weekday), holidays)


def upcoming_expiries(symbol: str, on: date, n: int = 4, holidays: Iterable[date] = ()) -> list[date]:
    """Next n expiries on or after `on` (holiday-adjusted to previous trading day)."""
    s = spec(symbol)
    hol = set(holidays)
    out: list[date] = []
    if s.weekly:
        d = on
        while len(out) < n:
            delta = (s.expiry_weekday - d.weekday()) % 7
            nominal = d + timedelta(days=delta)
            exp = previous_trading_day(nominal, hol)
            if exp >= on and exp not in out:
                out.append(exp)
            d = nominal + timedelta(days=1)
        return out
    y, m = on.year, on.month
    while len(out) < n:
        exp = monthly_expiry(symbol, y, m, hol)
        if exp >= on:
            out.append(exp)
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def atm_strike(spot: float, symbol: str) -> float:
    step = spec(symbol).strike_step
    return round(spot / step) * step
