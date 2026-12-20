"""Intraday helpers: session bars, opening range, VWAP, front-month futures."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from .timeutil import IST, MARKET_OPEN, to_ist


def bars_by_session(rows: list[dict]) -> dict[str, list[dict]]:
    """Group intraday rows (with 'datetime') by IST date, each sorted, keeping 09:15-15:30 bars."""
    out: dict[str, list[dict]] = {}
    for r in rows:
        dt = to_ist(r["datetime"])
        if not (time(9, 15) <= dt.time() < time(15, 30)):
            continue
        out.setdefault(dt.date().isoformat(), []).append({**r, "_dt": dt})
    for v in out.values():
        v.sort(key=lambda x: x["_dt"])
    return out


def minutes_from_open(dt: datetime) -> int:
    return (dt.hour * 60 + dt.minute) - (MARKET_OPEN.hour * 60 + MARKET_OPEN.minute)


def opening_range(bars: list[dict], minutes: int) -> dict | None:
    """High/low of bars that start within the first `minutes` after 09:15."""
    w = [b for b in bars if minutes_from_open(b["_dt"]) < minutes]
    if not w:
        return None
    return {"high": max(float(b["high"]) for b in w), "low": min(float(b["low"]) for b in w),
            "volume": sum(float(b.get("volume") or 0) for b in w), "bars": len(w),
            "complete": any(minutes_from_open(b["_dt"]) >= minutes for b in bars)}


def vwap(bars: list[dict]) -> float | None:
    pv = v = 0.0
    for b in bars:
        vol = float(b.get("volume") or 0)
        tp = (float(b["high"]) + float(b["low"]) + float(b["close"])) / 3
        pv += tp * vol; v += vol
    return pv / v if v else None


def resample(bars: list[dict], minutes: int) -> list[dict]:
    """1-minute (or any) bars -> N-minute bars aligned to 09:15."""
    out: dict[int, dict] = {}
    for b in bars:
        k = minutes_from_open(b["_dt"]) // minutes
        o = out.get(k)
        if o is None:
            out[k] = {"datetime": (b["_dt"].replace(second=0) - timedelta(minutes=minutes_from_open(b["_dt"]) % minutes)).isoformat(),
                      "_dt": b["_dt"] - timedelta(minutes=minutes_from_open(b["_dt"]) % minutes),
                      "open": float(b["open"]), "high": float(b["high"]), "low": float(b["low"]),
                      "close": float(b["close"]), "volume": float(b.get("volume") or 0), "oi": b.get("oi")}
        else:
            o["high"] = max(o["high"], float(b["high"])); o["low"] = min(o["low"], float(b["low"]))
            o["close"] = float(b["close"]); o["volume"] += float(b.get("volume") or 0); o["oi"] = b.get("oi")
    return [out[k] for k in sorted(out)]


def read_intraday_csv(path) -> list[dict]:
    import csv
    with open(path, newline="", encoding="utf-8-sig") as f:
        raw = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]
    out = []
    for r in raw:
        t = r.get("datetime") or r.get("timestamp") or r.get("time") or r.get("date")
        if not t or not r.get("close"):
            continue
        num = lambda k: float(r[k].replace(",", "")) if r.get(k) not in (None, "") else None
        c = num("close")
        out.append({"datetime": to_ist(t).isoformat(), "open": num("open") or c, "high": num("high") or c,
                    "low": num("low") or c, "close": c, "volume": num("volume") or 0.0, "oi": num("oi")})
    return out


def resolve_intraday(symbol: str, master_rows, today: date, stock_futures: bool = False) -> dict:
    """Which Dhan instrument to pull intraday bars for: index -> front future, stock -> cash (or future)."""
    from . import contracts, instruments, market as M
    try:
        spec = contracts.spec(symbol)
        is_index = True
    except KeyError:
        is_index = False
    if is_index:
        if spec.exchange != "NSE":
            raise KeyError(f"{symbol}: BSE index futures are not supported here")
        if not master_rows:
            raise KeyError(f"{symbol}: the instrument master is needed to find the front-month future")
        f = M.nearest_future(spec.symbol, master_rows, today, "FUTIDX")
        return {**f, "kind": "future", "lot_size": spec.lot_size, "underlying": spec.symbol}
    if stock_futures:
        f = M.nearest_future(symbol, master_rows, today, "FUTSTK")
        return {**f, "kind": "future", "lot_size": instruments.fno_lot_size(symbol, master_rows), "underlying": symbol.upper()}
    r = instruments.resolve_equity(symbol, master_rows)
    return {"security_id": r["security_id"], "segment": "NSE_EQ", "instrument": "EQUITY", "symbol": symbol.upper(),
            "kind": "equity_intraday", "lot_size": 1, "underlying": symbol.upper()}


def fetch_bars(client, inst: dict, start: date, end: date, interval: int) -> list[dict]:
    """Dhan intraday bars in <= 85-day chunks (Dhan caps each request at 90 days)."""
    rows, d = [], start
    while d <= end:
        e = min(end, d + timedelta(days=85))
        rows += client.intraday(inst["security_id"], inst["segment"], inst["instrument"], d.isoformat(),
                                (e + timedelta(days=1)).isoformat(), interval=interval, oi=inst["kind"] == "future")
        d = e + timedelta(days=1)
    return rows
