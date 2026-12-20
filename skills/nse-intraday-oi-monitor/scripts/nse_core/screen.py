"""Shared plumbing for the stock screeners: universe loading, RS rating, trend template.

RS rating follows the IBD idea: a weighted 12-month return (the latest
quarter counted twice), ranked across the universe as a 1-99 percentile.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

from . import indicators as I, market as M


# Named universes -> niftyindices.com constituent files (refreshed every 30 days when reachable).
NAMED = {"nifty50": "ind_nifty50list.csv", "nifty100": "ind_nifty100list.csv",
         "nifty200": "ind_nifty200list.csv", "nifty500": "ind_nifty500list.csv",
         "niftynext50": "ind_niftynext50list.csv", "midcap150": "ind_niftymidcap150list.csv",
         "smallcap250": "ind_niftysmallcap250list.csv"}
NAMED_URL = "https://www.niftyindices.com/IndexConstituent/{}"
UNIVERSE_DIR = M.HOME / "universes"


def named_universe(name: str, max_age_days: int = 30) -> Path:
    """Path to a cached constituents CSV for a named universe, downloading it if stale or missing."""
    import time
    import urllib.request
    fname = NAMED[name]
    p = UNIVERSE_DIR / fname
    age = (time.time() - p.stat().st_mtime) / 86400 if p.exists() else None
    if age is None or age > max_age_days:
        try:
            req = urllib.request.Request(NAMED_URL.format(fname), headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read()
            if b"Symbol" in body[:300]:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(body)
        except Exception:
            pass
    if not p.exists():
        raise SystemExit(f"ERROR: {name} constituents not found. Download {NAMED_URL.format(fname)} "
                         f"(niftyindices.com → index → Index constituents) to {p}, or pass the CSV path to --universe.")
    return p


def add_universe_args(p, default: str = "nifty50,nifty500") -> None:
    p.add_argument("--universe", default=default,
                   help="one or more, comma-separated: nifty50, nifty100, nifty200, nifty500, niftynext50, midcap150, smallcap250, "
                        "fno (NSE F&O stocks from the Dhan master), or a CSV/symbols file path")
    p.add_argument("--benchmark", default="NIFTY 500")
    p.add_argument("--limit", type=int, help="first N symbols only (testing)")
    p.add_argument("--symbols", help="comma-separated symbols instead of a universe")


def universe_meta(path) -> dict[str, dict]:
    """Symbol -> {'industry', 'name'} from an NSE constituents CSV; {} for plain lists."""
    p = Path(path)
    if not p.exists() or "," not in (p.read_text(encoding="utf-8-sig").splitlines() or [""])[0]:
        return {}
    out = {}
    with open(p, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            sym = (r.get("symbol") or "").upper()
            if sym:
                out[sym] = {"industry": r.get("industry") or r.get("sector") or "",
                            "name": r.get("company name") or r.get("name") or sym}
    return out


def load_symbols(a, src: M.CandleSource) -> tuple[list[str], dict]:
    if getattr(a, "symbols", None):
        syms = [s.strip().upper() for s in a.symbols.split(",") if s.strip()]
        meta = {}
    elif a.universe == "fno":
        if not src.master_rows:
            raise SystemExit("ERROR: --universe fno needs the Dhan instrument master (--scrip-master). "
                             "Or pass a constituents CSV such as ind_nifty500list.csv.")
        syms, meta = M.fno_stocks(src.master_rows), {}
    else:
        syms, meta = [], {}
        parts = [x.strip() for x in a.universe.split(",") if x.strip()]
        skipped = []
        for part in parts:
            try:
                path = named_universe(part.lower()) if part.lower() in NAMED else part
            except SystemExit as e:
                if len(parts) == 1:
                    raise
                skipped.append(str(e).replace("ERROR: ", ""))
                continue
            got = M.load_universe(path)
            m = universe_meta(path)
            for sym in got:
                if sym not in meta:
                    meta[sym] = dict(m.get(sym, {}))
                    syms.append(sym)
                meta[sym].setdefault("universes", []).append(part.lower())
        if not syms:
            raise SystemExit("ERROR: no universe could be loaded. " + " ".join(skipped))
        src.notes.extend(skipped)
    if getattr(a, "limit", None):
        syms = syms[:a.limit]
    return syms, meta


def load_candles(src: M.CandleSource, symbols: list[str], days: int, quiet: bool = False,
                 min_rows: int = 2) -> tuple[dict[str, list[dict]], list[str]]:
    data, missing = {}, []
    for i, s in enumerate(symbols, 1):
        try:
            rows = src.daily(s, days=days)
        except Exception as e:  # one bad symbol shouldn't stop a 500-stock scan
            missing.append(f"{s} ({e.__class__.__name__}: {str(e)[:120]})")
            continue
        if len(rows) >= min_rows:
            data[s] = rows
        else:
            missing.append(f"{s} (only {len(rows)} rows)")
        if not quiet and i % 100 == 0:
            print(f"  ...{i}/{len(symbols)}", file=sys.stderr)
    return data, missing


def weighted_return(c: list[float]) -> float | None:
    """IBD-style: 0.4 x 3m + 0.2 x 6m + 0.2 x 9m + 0.2 x 12m return (%). Shorter history: what's available."""
    parts = []
    for n, w in ((63, 0.4), (126, 0.2), (189, 0.2), (252, 0.2)):
        if len(c) > n:
            parts.append((w, c[-1] / c[-1 - n] - 1))
    if not parts:
        return None
    tw = sum(w for w, _ in parts)
    return 100 * sum(w * r for w, r in parts) / tw


def rs_ratings(closes_by_sym: dict[str, list[float]]) -> dict[str, int]:
    """1-99 percentile rank of weighted_return across the universe."""
    wr = {s: weighted_return(c) for s, c in closes_by_sym.items()}
    wr = {s: v for s, v in wr.items() if v is not None}
    order = sorted(wr, key=lambda s: wr[s])
    n = len(order)
    return {s: max(1, min(99, int(round(1 + 98 * i / max(1, n - 1))))) for i, s in enumerate(order)}


def ret(c: list[float], n: int) -> float | None:
    return round(100 * (c[-1] / c[-1 - n] - 1), 2) if len(c) > n and c[-1 - n] else None


def rs_line_new_high(c: list[float], bench: dict[str, float], dates: list[str], lookback: int = 252) -> bool | None:
    """Stock/benchmark ratio at its highest close of the lookback window."""
    pts = [(d, x / bench[d]) for d, x in zip(dates, c) if d in bench and bench[d]]
    if len(pts) < 60:
        return None
    rs = [p[1] for p in pts[-lookback:]]
    return rs[-1] >= max(rs) * 0.999


def trend_template(rows: list[dict], rs_rating: int | None = None, min_rs: int = 70) -> dict:
    """Minervini's 8-point trend template. Returns {'pass': bool, 'checks': {...}, 'failed': [...]}."""
    c = M.closes(rows)
    s50, s150, s200 = I.sma(c, 50)[-1], I.sma(c, 150)[-1], I.sma(c, 200)
    hi = max(float(r["high"]) for r in rows[-252:])
    lo = min(float(r["low"]) for r in rows[-252:])
    px = c[-1]
    s200_now, s200_ago = s200[-1], (s200[-22] if len(s200) > 22 else None)
    ch = {
        "price_above_150_and_200": bool(s150 and s200_now and px > s150 and px > s200_now),
        "sma150_above_sma200": bool(s150 and s200_now and s150 > s200_now),
        "sma200_rising_1m": bool(s200_now and s200_ago and s200_now > s200_ago),
        "sma50_above_150_and_200": bool(s50 and s150 and s200_now and s50 > s150 and s50 > s200_now),
        "price_above_sma50": bool(s50 and px > s50),
        "at_least_25pct_above_52w_low": px >= 1.25 * lo,
        "within_25pct_of_52w_high": px >= 0.75 * hi,
        "rs_rating_ok": (rs_rating is None) or rs_rating >= min_rs,
    }
    return {"pass": all(ch.values()), "score": sum(ch.values()), "checks": ch,
            "failed": [k for k, v in ch.items() if not v],
            "pct_from_52w_high": round(100 * (px / hi - 1), 2), "pct_above_52w_low": round(100 * (px / lo - 1), 2)}


def avg(xs) -> float:
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else 0.0


def turnover_cr(rows: list[dict], n: int = 20) -> float:
    """Average daily traded value in Rs crore over n sessions (close x volume)."""
    w = rows[-n:]
    return avg([float(r["close"]) * float(r.get("volume") or 0) for r in w]) / 1e7


def tag(meta: dict, sym: str) -> str:
    """Short membership tag such as 'N50' for display."""
    u = meta.get(sym, {}).get("universes", [])
    return "N50" if "nifty50" in u else ""
