"""IST time helpers and NSE session constants."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), name="IST")

MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)
# Most brokers (Dhan included) auto square-off intraday F&O around 15:15-15:25.
DEFAULT_SQUARE_OFF = time(15, 15)


def now_ist() -> datetime:
    return datetime.now(IST)


def to_ist(ts) -> datetime:
    """Convert epoch seconds, ISO string or datetime to an aware IST datetime."""
    if isinstance(ts, datetime):
        return ts.astimezone(IST) if ts.tzinfo else ts.replace(tzinfo=IST)
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(float(ts), tz=IST)
    s = str(ts).strip()
    if s.isdigit():
        return datetime.fromtimestamp(float(s), tz=IST)
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt.astimezone(IST) if dt.tzinfo else dt.replace(tzinfo=IST)


def parse_date(s) -> date:
    if isinstance(s, datetime):
        return s.date()
    if isinstance(s, date):
        return s
    return date.fromisoformat(str(s)[:10])


def parse_hhmm(s: str) -> time:
    h, m = str(s).split(":")[:2]
    return time(int(h), int(m))


def is_weekday(d: date) -> bool:
    return d.weekday() < 5
