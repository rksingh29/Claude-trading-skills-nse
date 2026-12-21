"""Market data plumbing for the regime skills: index ids, universes and cached candles.

Data sources, in order of preference for each series:
  1. --data-dir with <SYMBOL>.csv files (date,open,high,low,close[,volume]) the
     user exported (Dhan, NSE, TradingView, broker terminal ...)
  2. a fresh on-disk cache in ~/.nse-trading/cache/daily/
  3. Dhan /charts/historical (needs credentials), which then fills the cache

Index security ids: the main F&O indices are fixed in contracts.INDEX_SPECS.
Sector indices and India VIX are looked up by name in Dhan's instrument
master (segment IDX_I). ~/.nse-trading/index_ids.json can pin any id.
"""
from __future__ import annotations

import csv
import json
import os
import re
import time
from datetime import date, timedelta
from pathlib import Path

from . import contracts, instruments
from .timeutil import now_ist, parse_date, to_ist

HOME = Path(os.environ.get("NSE_TRADING_HOME", str(Path.home() / ".nse-trading")))
CACHE = HOME / "cache" / "daily"

# Display name -> names it may carry in the Dhan master / NSE files.
INDEX_NAMES: dict[str, list[str]] = {
    "NIFTY 50": ["NIFTY", "NIFTY 50"],
    "NIFTY BANK": ["BANKNIFTY", "NIFTY BANK"],
    "NIFTY FIN SERVICE": ["FINNIFTY", "NIFTY FIN SERVICE", "NIFTY FINANCIAL SERVICES"],
    "NIFTY MIDCAP SELECT": ["MIDCPNIFTY", "NIFTY MID SELECT", "NIFTY MIDCAP SELECT"],
    "SENSEX": ["SENSEX"],
    "INDIA VIX": ["INDIA VIX", "INDIAVIX", "VIX"],
    "NIFTY 500": ["NIFTY 500", "NIFTY500"],
    "NIFTY NEXT 50": ["NIFTY NEXT 50", "NIFTYJR", "NIFTY JUNIOR"],
    "NIFTY MIDCAP 100": ["NIFTY MIDCAP 100", "NIFTY MIDCAP100", "NIFTYMCAP100"],
    "NIFTY SMALLCAP 100": ["NIFTY SMLCAP 100", "NIFTY SMALLCAP 100", "NIFTYSMLCAP100"],
    "NIFTY IT": ["NIFTY IT", "NIFTYIT", "CNXIT"],
    "NIFTY AUTO": ["NIFTY AUTO", "NIFTYAUTO", "CNXAUTO"],
    "NIFTY PHARMA": ["NIFTY PHARMA", "NIFTYPHARMA", "CNXPHARMA"],
    "NIFTY FMCG": ["NIFTY FMCG", "NIFTYFMCG", "CNXFMCG"],
    "NIFTY METAL": ["NIFTY METAL", "NIFTYMETAL", "CNXMETAL"],
    "NIFTY REALTY": ["NIFTY REALTY", "NIFTYREALTY", "CNXREALTY"],
    "NIFTY PSU BANK": ["NIFTY PSU BANK", "NIFTYPSUBANK", "CNXPSUBANK"],
    "NIFTY PVT BANK": ["NIFTY PVT BANK", "NIFTY PRIVATE BANK", "NIFTYPVTBANK"],
    "NIFTY ENERGY": ["NIFTY ENERGY", "NIFTYENERGY", "CNXENERGY"],
    "NIFTY MEDIA": ["NIFTY MEDIA", "NIFTYMEDIA", "CNXMEDIA"],
    "NIFTY INFRA": ["NIFTY INFRA", "NIFTYINFRA", "CNXINFRA"],
    "NIFTY HEALTHCARE": ["NIFTY HEALTHCARE", "NIFTY HEALTHCARE INDEX", "NIFTYHEALTHCARE"],
    "NIFTY CONSUMER DURABLES": ["NIFTY CONSR DURBL", "NIFTY CONSUMER DURABLES"],
    "NIFTY OIL AND GAS": ["NIFTY OIL AND GAS", "NIFTY OIL & GAS"],
    "NIFTY CPSE": ["NIFTY CPSE", "CPSE"],
    "NIFTY PSE": ["NIFTY PSE", "CNXPSE"],
    "NIFTY COMMODITIES": ["NIFTY COMMODITIES", "CNXCOMMODITIES"],
}

SECTORS = ["NIFTY BANK", "NIFTY IT", "NIFTY AUTO", "NIFTY PHARMA", "NIFTY FMCG", "NIFTY METAL",
           "NIFTY REALTY", "NIFTY PSU BANK", "NIFTY ENERGY", "NIFTY FIN SERVICE", "NIFTY PVT BANK",
           "NIFTY MEDIA", "NIFTY INFRA", "NIFTY HEALTHCARE", "NIFTY CONSUMER DURABLES", "NIFTY OIL AND GAS"]
CORE_SECTORS = SECTORS[:9]

# India VIX is IDX_I 21 in Dhan's master; the master lookup still wins if it differs.
_FIXED = {"NIFTY 50": 13, "NIFTY BANK": 25, "NIFTY FIN SERVICE": 27, "NIFTY MIDCAP SELECT": 442,
          "SENSEX": 51, "INDIA VIX": 21}


def norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(s).upper())


def canonical(name: str) -> str:
    n = norm(name)
    for disp, al in INDEX_NAMES.items():
        if n == norm(disp) or any(n == norm(a) for a in al):
            return disp
    try:
        sym = contracts.spec(name).symbol
        return {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK", "FINNIFTY": "NIFTY FIN SERVICE",
                "MIDCPNIFTY": "NIFTY MIDCAP SELECT", "SENSEX": "SENSEX"}[sym]
    except KeyError:
        return name.upper()


# ---- instrument master with freshness ------------------------------------------
def master_age_hours(path=None) -> float | None:
    p = instruments.master_path(path)
    return (time.time() - p.stat().st_mtime) / 3600 if p.exists() else None


def ensure_master(path=None, max_age_hours: float = 20, download: bool = True) -> tuple[list[dict], str]:
    """Load the instrument master, re-downloading it when older than max_age_hours.

    Returns (rows, note). If the download fails the stale copy is used and
    the note says so; if there is no copy at all, FileNotFoundError.
    """
    age = master_age_hours(path)
    note = ""
    if download and (age is None or age > max_age_hours):
        try:
            instruments.download_master(path)
            note = "instrument master downloaded"
        except Exception as e:  # network blocked, etc.
            note = f"instrument master download failed ({e.__class__.__name__}); "
            note += "using cached copy" if age is not None else "no copy available"
    elif age is not None:
        note = f"instrument master is {age:.0f}h old"
    return instruments.load_master(path), note


def _pins() -> dict:
    p = HOME / "index_ids.json"
    if p.exists():
        try:
            return {canonical(k): int(v) for k, v in json.loads(p.read_text()).items()}
        except (ValueError, TypeError):
            pass
    return {}


def index_ids_from_master(rows: list[dict]) -> dict[str, int]:
    """Map canonical index name -> security id for every IDX_I row we recognise."""
    found = {}
    wanted = {norm(a): disp for disp, al in INDEX_NAMES.items() for a in [disp, *al]}
    for r in rows:
        if (instruments._get(r, "instrument") or "").upper() != "INDEX":
            continue
        for key in ("symbol", "custom", "underlying"):
            disp = wanted.get(norm(instruments._get(r, key) or ""))
            if disp and disp not in found:
                try:
                    found[disp] = int(float(instruments._get(r, "sid")))
                except (TypeError, ValueError):
                    pass
                break
    return found


def index_id(name: str, master_rows: list[dict] | None = None) -> int:
    disp = canonical(name)
    pins = _pins()
    if disp in pins:
        return pins[disp]
    if master_rows:
        m = index_ids_from_master(master_rows)
        if disp in m:
            return m[disp]
    if disp in _FIXED:
        return _FIXED[disp]
    raise KeyError(f"No Dhan security id for index '{name}'. Download the instrument master "
                   f"(--scrip-master) or pin it in {HOME / 'index_ids.json'}.")


# ---- universes ------------------------------------------------------------------
def load_universe(path) -> list[str]:
    """Symbols from an NSE index constituents CSV (column 'Symbol') or one symbol per line."""
    p = Path(path)
    text = p.read_text(encoding="utf-8-sig")
    first = text.splitlines()[0] if text else ""
    if "," in first:
        with open(p, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        col = next((c for c in rows[0] if c and c.strip().lower() in ("symbol", "ticker", "tradingsymbol")), None)
        if not col:
            raise ValueError(f"{p}: no Symbol column")
        return [r[col].strip().upper() for r in rows if r.get(col, "").strip()]
    return [ln.strip().upper().replace(".NS", "") for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]


def fno_stocks(master_rows: list[dict]) -> list[str]:
    """Underlyings with NSE stock futures in the master: a free proxy universe (~200 liquid stocks)."""
    out = set()
    for r in master_rows:
        if (instruments._get(r, "exch") == "NSE" and (instruments._get(r, "instrument") or "").upper() == "FUTSTK"):
            u = (instruments._get(r, "underlying") or "").upper().strip()
            if not u:
                u = (instruments._get(r, "symbol") or "").split("-")[0].upper()
            if u:
                out.add(u)
    return sorted(out)


# ---- candles --------------------------------------------------------------------
def read_candle_csv(path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        raw = list(csv.DictReader(f))
    rows = []
    for r in raw:
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
        d = r.get("date") or r.get("datetime") or r.get("timestamp") or r.get("time")
        if not d or not r.get("close"):
            continue
        try:
            dd = to_ist(d).date() if d.isdigit() else parse_date(d)
        except ValueError:
            from .participants import parse_any_date
            dd = parse_any_date(d)
        def f(k, default=None):
            v = r.get(k, "").replace(",", "")
            return float(v) if v not in ("", "-", "None") else default
        c = f("close")
        rows.append({"date": dd.isoformat(), "open": f("open", c), "high": f("high", c), "low": f("low", c),
                     "close": c, "volume": f("volume", 0.0) or f("shares traded", 0.0) or 0.0,
                     "oi": f("oi")})
    rows.sort(key=lambda x: x["date"])
    return rows


def write_candle_csv(path, rows: list[dict]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["date", "open", "high", "low", "close", "volume", "oi"], extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def _file_key(symbol: str) -> str:
    return re.sub(r"[^A-Z0-9_-]", "_", symbol.upper().replace(" ", "_"))


def find_csv(data_dir, symbol: str) -> Path | None:
    if not data_dir:
        return None
    d = Path(data_dir)
    cands = {symbol, symbol.upper(), _file_key(symbol), symbol.upper().replace(" ", ""), canonical(symbol),
             _file_key(canonical(symbol))}
    for c in cands:
        for ext in (".csv", ".CSV"):
            p = d / f"{c}{ext}"
            if p.exists():
                return p
    want = norm(symbol)
    for p in d.glob("*.csv"):
        if norm(p.stem) in (want, norm(canonical(symbol))):
            return p
    return None


class CandleSource:
    """Fetch daily candles for indices and NSE stocks with CSV, cache and Dhan fallbacks."""

    def __init__(self, data_dir=None, client=None, master_rows=None, cache_dir=CACHE,
                 use_cache: bool = True, today: date | None = None):
        self.data_dir = data_dir
        self.client = client
        self.master_rows = master_rows
        self.cache_dir = Path(cache_dir)
        self.use_cache = use_cache
        self.today = today or now_ist().date()
        self.notes: list[str] = []
        self.master_note: str | None = None
        self.master_loader = None  # called once, the first time a stock needs its Dhan id

    def _resolve(self, symbol: str) -> tuple[str, str, str]:
        disp = canonical(symbol)
        if disp in INDEX_NAMES:
            try:
                return str(index_id(disp, self.master_rows)), "IDX_I", "INDEX"
            except KeyError as e:
                raise KeyError(f"{e}" + (f" ({self.master_note})" if self.master_note else "")) from None
        if self.master_rows is None and self.master_loader is not None:
            loader, self.master_loader = self.master_loader, None
            try:
                self.master_rows, note = loader()
                if note:
                    self.notes.append(note)
            except FileNotFoundError as e:
                self.master_note = str(e)
        if self.master_rows is None:
            raise KeyError(f"{symbol}: need the instrument master to find its Dhan id"
                           + (f" ({self.master_note})" if self.master_note else ""))
        r = instruments.resolve_equity(symbol, self.master_rows)
        return str(r["security_id"]), "NSE_EQ", "EQUITY"

    def daily(self, symbol: str, days: int = 400) -> list[dict]:
        """Daily candles ending on or before self.today, oldest first."""
        end = self.today.isoformat()
        return [r for r in self._daily(symbol, days) if r["date"] <= end]

    def _daily(self, symbol: str, days: int) -> list[dict]:
        start = self.today - timedelta(days=int(days * 1.5) + 10)
        p = find_csv(self.data_dir, symbol)
        if p:
            return [r for r in read_candle_csv(p) if r["date"] >= start.isoformat()]
        cp = self.cache_dir / f"{_file_key(canonical(symbol))}.csv"
        cached = read_candle_csv(cp) if (self.use_cache and cp.exists()) else []
        fresh_enough = cached and cached[0]["date"] <= start.isoformat() and \
            (self.today - parse_date(cached[-1]["date"])).days <= self._stale_days()
        if fresh_enough:
            return [r for r in cached if r["date"] >= start.isoformat()]
        if self.client is None:
            if cached:
                self.notes.append(f"{symbol}: using cached candles to {cached[-1]['date']} (no Dhan client)")
                return [r for r in cached if r["date"] >= start.isoformat()]
            raise FileNotFoundError(f"No candles for {symbol}: no CSV in --data-dir, no cache, no Dhan credentials")
        sid, seg, ins = self._resolve(symbol)
        got = self.client.daily(sid, seg, ins, start.isoformat(), (self.today + timedelta(days=1)).isoformat())
        rows = [{**r, "date": r["datetime"][:10]} for r in got]
        fetched = rows
        if self.use_cache and rows:
            merged = {r["date"]: r for r in cached}
            merged.update({r["date"]: r for r in rows})
            write_candle_csv(cp, [merged[k] for k in sorted(merged)])
        return [r for r in fetched if r["date"] >= start.isoformat()]

    def _stale_days(self) -> int:
        # Allow a weekend plus a holiday before refetching.
        wd = self.today.weekday()
        return {0: 3, 5: 1, 6: 2}.get(wd, 1) + 1


def closes(rows: list[dict]) -> list[float]:
    return [float(r["close"]) for r in rows]


def align(series: dict[str, list[dict]]) -> tuple[list[str], dict[str, list[float]]]:
    """Inner-join several candle lists on date; returns (dates, {name: closes})."""
    common = None
    maps = {}
    for k, rows in series.items():
        m = {r["date"]: float(r["close"]) for r in rows}
        maps[k] = m
        common = set(m) if common is None else common & set(m)
    dates = sorted(common or [])
    return dates, {k: [m[d] for d in dates] for k, m in maps.items()}


def dhan_client_or_none(notes: list[str] | None = None):
    from .dhan_client import DhanAuthError, DhanClient
    try:
        return DhanClient()
    except DhanAuthError as e:
        if notes is not None:
            notes.append(str(e))
        return None


# ---- shared CLI plumbing --------------------------------------------------------
def add_source_args(p) -> None:
    g = p.add_argument_group("data source")
    g.add_argument("--data-dir", help="folder of <SYMBOL>.csv daily candles (date,open,high,low,close,volume)")
    g.add_argument("--scrip-master", help="path to Dhan api-scrip-master.csv")
    g.add_argument("--no-dhan", action="store_true", help="never call Dhan; use CSVs and cache only")
    g.add_argument("--no-cache", action="store_true")
    g.add_argument("--as-of", help="evaluate as of this date (YYYY-MM-DD); default today IST")


def source_from_args(a, need_master: bool = False) -> CandleSource:
    notes: list[str] = []
    master_note = None
    client = None if a.no_dhan else dhan_client_or_none(notes)
    rows = None
    if need_master or a.scrip_master:
        try:
            rows, note = ensure_master(a.scrip_master, download=not a.no_dhan)
            if note:
                notes.append(note)
        except FileNotFoundError as e:
            master_note = str(e)
            if not a.data_dir:
                notes.append(master_note)
    today = parse_date(a.as_of) if a.as_of else None
    src = CandleSource(a.data_dir, client, rows, use_cache=not a.no_cache, today=today)
    src.notes.extend(notes)
    src.master_note = master_note
    if rows is None and client is not None and not master_note:
        # Stocks need the master to find their Dhan ids; load it on first use (indices don't).
        src.master_loader = lambda: ensure_master(a.scrip_master, download=True)
    return src


def trim_to(rows: list[dict], as_of: date | None) -> list[dict]:
    if not as_of:
        return rows
    return [r for r in rows if r["date"] <= as_of.isoformat()]


def nearest_future(underlying: str, master_rows: list[dict], today: date, instrument: str = "FUTIDX") -> dict:
    """Front-month future for an underlying (index: FUTIDX, stock: FUTSTK) from the master.
    SENSEX futures are on BSE (segment BSE_FNO); everything else is NSE_FNO."""
    u = contracts.ALIASES.get(underlying.upper(), underlying.upper())
    try:
        exch = contracts.spec(u).exchange if instrument == "FUTIDX" else "NSE"
    except KeyError:
        exch = "NSE"
    best = None
    for r in master_rows:
        if (instruments._get(r, "exch") != exch
                or (instruments._get(r, "instrument") or "").upper() != instrument):
            continue
        und = (instruments._get(r, "underlying") or "").upper().strip()
        sym = (instruments._get(r, "symbol") or "").upper()
        if und != u and not sym.startswith(u + "-"):
            continue
        exp = (instruments._get(r, "expiry") or "")[:10]
        if not exp or exp < today.isoformat():
            continue
        if best is None or exp < best["expiry"]:
            best = {"security_id": instruments._get(r, "sid"), "expiry": exp, "symbol": sym,
                    "segment": f"{exch}_FNO", "instrument": instrument}
    if not best:
        raise KeyError(f"no live {instrument} for {underlying} in the instrument master")
    return best
