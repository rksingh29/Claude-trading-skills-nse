"""Minimal DhanHQ v2 data client (stdlib only, no orders).

Endpoints mirror Dhan's official Python SDK (dhanhq 2.3.0):
  POST /charts/historical        daily candles
  POST /charts/intraday          1/5/15/25/60-minute candles
  POST /charts/rollingoption     expired options by ATM offset
  POST /optionchain              live chain with greeks, IV, OI
  POST /optionchain/expirylist   expiry dates for an underlying
  POST /marketfeed/ltp | /ohlc | /quote
  GET  /positions | /holdings | /fundlimit | /trades   (read-only portfolio)

Credentials: DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN environment variables
(or ~/.nse-trading/dhan.env with KEY=VALUE lines). The token is never
printed or written to output files.

This client deliberately has no order-placement methods: the skills in
this project analyse and plan; they never trade. Every request goes through
an allowlist (READ_ONLY_POST, READ_ONLY_GET); anything else, such as
/orders, DELETE /positions or /positions/convert, is refused before it
leaves the machine.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE_URL = "https://api.dhan.co/v2"

SEG_INDEX = "IDX_I"
SEG_NSE_EQ = "NSE_EQ"
SEG_NSE_FNO = "NSE_FNO"
SEG_BSE_FNO = "BSE_FNO"

INSTR_INDEX = "INDEX"
INSTR_EQUITY = "EQUITY"
INSTR_FUTIDX = "FUTIDX"
INSTR_OPTIDX = "OPTIDX"
INSTR_FUTSTK = "FUTSTK"
INSTR_OPTSTK = "OPTSTK"

# The only endpoints this client will call. Data and portfolio reads only.
READ_ONLY_POST = frozenset({
    "/charts/historical", "/charts/intraday", "/charts/rollingoption",
    "/optionchain", "/optionchain/expirylist",
    "/marketfeed/ltp", "/marketfeed/ohlc", "/marketfeed/quote",
})
READ_ONLY_GET = frozenset({"/positions", "/holdings", "/fundlimit", "/trades"})

# Dhan documents option chain at 1 request per 3 seconds.
_MIN_GAP = {"/optionchain": 3.05}
_DEFAULT_GAP = 0.25


class DhanError(RuntimeError):
    pass


class DhanAuthError(DhanError):
    pass


class ReadOnlyViolation(DhanError):
    """Raised for any endpoint outside the read-only allowlist."""


def _load_env_file() -> dict:
    p = Path(os.environ.get("DHAN_ENV_FILE", str(Path.home() / ".nse-trading" / "dhan.env")))
    out = {}
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def credentials() -> tuple[str | None, str | None]:
    env = _load_env_file()
    cid = os.environ.get("DHAN_CLIENT_ID") or env.get("DHAN_CLIENT_ID")
    tok = os.environ.get("DHAN_ACCESS_TOKEN") or env.get("DHAN_ACCESS_TOKEN")
    return cid, tok


class DhanClient:
    def __init__(self, client_id: str | None = None, access_token: str | None = None,
                 base_url: str = BASE_URL, timeout: float = 30.0, transport=None, get_transport=None):
        cid, tok = credentials()
        self.client_id = client_id or cid
        self.access_token = access_token or tok
        if not self.client_id or not self.access_token:
            raise DhanAuthError(
                "Dhan credentials missing. Set DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN "
                "(or ~/.nse-trading/dhan.env), or pass --from-csv with data you exported.")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._transport = transport or self._urllib_post
        self._get_transport = get_transport or self._urllib_get
        self._last_call: dict[str, float] = {}

    # ---- transport -------------------------------------------------------
    def _urllib_post(self, url: str, headers: dict, body: bytes) -> tuple[int, bytes]:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except urllib.error.URLError as e:
            raise DhanError(f"Cannot reach Dhan API ({e.reason}). "
                            "If this runs in a sandbox, allow api.dhan.co or use --from-csv.") from e

    def _urllib_get(self, url: str, headers: dict) -> tuple[int, bytes]:
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except urllib.error.URLError as e:
            raise DhanError(f"Cannot reach Dhan API ({e.reason}). "
                            "If this runs in a sandbox, allow api.dhan.co.") from e

    def _throttle(self, endpoint: str) -> None:
        gap = _MIN_GAP.get(endpoint, _DEFAULT_GAP)
        last = self._last_call.get(endpoint)
        if last is not None:
            wait = gap - (time.monotonic() - last)
            if wait > 0:
                time.sleep(wait)
        self._last_call[endpoint] = time.monotonic()

    def _headers(self) -> dict:
        return {"access-token": self.access_token, "client-id": self.client_id,
                "Content-Type": "application/json", "Accept": "application/json"}

    def _check(self, status: int, raw: bytes, endpoint: str):
        """Parse a response; return (data, retry?) or raise."""
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            data = {"raw": raw[:200].decode(errors="replace")}
        if 200 <= status < 300:
            return data, False
        if status == 429:
            return data, True
        if not isinstance(data, dict):
            data = {"raw": str(data)[:200]}
        msg = data.get("errorMessage") or data.get("remarks") or data
        code = data.get("errorCode", status)
        if status in (401, 403) or str(code).startswith("DH-901"):
            raise DhanAuthError(f"Dhan auth failed ({code}): {msg}. Access tokens expire daily; "
                                "generate a new one on web.dhan.co.")
        raise DhanError(f"Dhan {endpoint} failed ({code}): {msg}")

    def get(self, endpoint: str, retries: int = 2):
        """GET a read-only portfolio endpoint (positions, holdings, fundlimit, trades)."""
        if endpoint.rstrip("/") not in READ_ONLY_GET:
            raise ReadOnlyViolation(f"{endpoint} is not a read-only endpoint; this client never trades")
        for attempt in range(retries + 1):
            self._throttle(endpoint)
            status, raw = self._get_transport(self.base_url + endpoint, self._headers())
            data, retry = self._check(status, raw, endpoint)
            if not retry:
                return data
            if attempt < retries:
                time.sleep(3 * (attempt + 1))
        raise DhanError(f"Dhan {endpoint} rate-limited after retries")

    def post(self, endpoint: str, payload: dict, retries: int = 2) -> dict:
        if endpoint not in READ_ONLY_POST:
            raise ReadOnlyViolation(f"{endpoint} is not a read-only data endpoint; this client never trades")
        body = json.dumps({**payload, "dhanClientId": self.client_id}).encode()
        for attempt in range(retries + 1):
            self._throttle(endpoint)
            status, raw = self._transport(self.base_url + endpoint, self._headers(), body)
            data, retry = self._check(status, raw, endpoint)
            if not retry:
                return data
            if attempt < retries:
                time.sleep(3 * (attempt + 1))
        raise DhanError(f"Dhan {endpoint} rate-limited after retries")

    # ---- candles ---------------------------------------------------------
    def daily(self, security_id, segment: str, instrument: str, from_date: str, to_date: str,
              expiry_code: int = 0, oi: bool = False) -> list[dict]:
        data = self.post("/charts/historical", {
            "securityId": str(security_id), "exchangeSegment": segment, "instrument": instrument,
            "expiryCode": expiry_code, "oi": oi, "fromDate": from_date, "toDate": to_date})
        return candles_to_rows(data)

    def intraday(self, security_id, segment: str, instrument: str, from_date: str, to_date: str,
                 interval: int = 5, oi: bool = False) -> list[dict]:
        if interval not in (1, 5, 15, 25, 60):
            raise ValueError("interval must be 1, 5, 15, 25 or 60")
        data = self.post("/charts/intraday", {
            "securityId": str(security_id), "exchangeSegment": segment, "instrument": instrument,
            "interval": interval, "oi": oi, "fromDate": from_date, "toDate": to_date})
        return candles_to_rows(data)

    def rolling_option(self, underlying_id, segment: str, instrument: str, expiry_flag: str,
                       expiry_code: int, strike: str, option_type: str, from_date: str, to_date: str,
                       interval: int = 5,
                       fields=("open", "high", "low", "close", "iv", "volume", "strike", "oi", "spot")) -> dict:
        return self.post("/charts/rollingoption", {
            "securityId": str(underlying_id), "exchangeSegment": segment, "instrument": instrument,
            "expiryFlag": expiry_flag, "expiryCode": expiry_code, "strike": strike,
            "drvOptionType": option_type, "requiredData": list(fields),
            "fromDate": from_date, "toDate": to_date, "interval": interval})

    # ---- options ---------------------------------------------------------
    def expiry_list(self, underlying_id, segment: str = SEG_INDEX) -> list[str]:
        data = self.post("/optionchain/expirylist",
                         {"UnderlyingScrip": int(underlying_id), "UnderlyingSeg": segment})
        return sorted(data.get("data", []))

    def option_chain(self, underlying_id, expiry: str, segment: str = SEG_INDEX) -> dict:
        data = self.post("/optionchain", {"UnderlyingScrip": int(underlying_id),
                                          "UnderlyingSeg": segment, "Expiry": expiry})
        return chain_to_rows(data, expiry)

    # ---- quotes ----------------------------------------------------------
    def quote(self, instruments: dict[str, list]) -> dict[tuple[str, str], dict]:
        """Full quote with 5-level market depth, total buy/sell quantity, volume and OI."""
        data = self.post("/marketfeed/quote", {seg: [int(x) for x in ids] for seg, ids in instruments.items()})
        out = {}
        for seg, items in (data.get("data") or {}).items():
            for sid, q in items.items():
                if isinstance(q, dict):
                    out[(seg, str(sid))] = q
        return out

    def ltp(self, instruments: dict[str, list]) -> dict[tuple[str, str], float]:
        data = self.post("/marketfeed/ltp", {seg: [int(x) for x in ids] for seg, ids in instruments.items()})
        out = {}
        for seg, items in (data.get("data") or {}).items():
            for sid, q in items.items():
                if isinstance(q, dict) and "last_price" in q:
                    out[(seg, str(sid))] = float(q["last_price"])
        return out


# ---- normalisers (pure, testable) -------------------------------------------
def candles_to_rows(data: dict) -> list[dict]:
    """Dhan returns column arrays; turn them into row dicts with IST timestamps."""
    from .timeutil import to_ist
    if "data" in data and isinstance(data["data"], dict) and "close" in data["data"]:
        data = data["data"]
    ts = data.get("timestamp") or data.get("start_Time") or []
    n = len(ts)
    oi = data.get("open_interest") or []
    rows = []
    for i in range(n):
        rows.append({
            "datetime": to_ist(ts[i]).isoformat(),
            "open": float(data["open"][i]), "high": float(data["high"][i]),
            "low": float(data["low"][i]), "close": float(data["close"][i]),
            "volume": float((data.get("volume") or [0] * n)[i]),
            "oi": float(oi[i]) if i < len(oi) else None,
        })
    return rows


CHAIN_COLUMNS = ["expiry", "strike", "option_type", "ltp", "iv", "delta", "gamma", "theta", "vega",
                 "oi", "prev_oi", "volume", "bid", "ask", "bid_qty", "ask_qty", "prev_close", "security_id"]


def chain_to_rows(data: dict, expiry: str) -> dict:
    """Normalise /optionchain into {'spot': float, 'expiry': str, 'rows': [...]}."""
    d = data.get("data", data)
    spot = float(d.get("last_price") or 0)
    rows = []
    for strike_key, legs in (d.get("oc") or {}).items():
        strike = float(strike_key)
        for side, opt in (("ce", "CE"), ("pe", "PE")):
            leg = (legs or {}).get(side)
            if not leg:
                continue
            g = leg.get("greeks") or {}
            iv = leg.get("implied_volatility")
            rows.append({
                "expiry": expiry, "strike": strike, "option_type": opt,
                "ltp": _f(leg.get("last_price")),
                # Dhan reports IV in percent (e.g. 12.5); store as a fraction.
                "iv": (_f(iv) / 100.0) if iv not in (None, "") and _f(iv) > 1.5 else _f(iv),
                "delta": _f(g.get("delta")), "gamma": _f(g.get("gamma")),
                "theta": _f(g.get("theta")), "vega": _f(g.get("vega")),
                "oi": _f(leg.get("oi")), "prev_oi": _f(leg.get("previous_oi")),
                "volume": _f(leg.get("volume")),
                "bid": _f(leg.get("top_bid_price")), "ask": _f(leg.get("top_ask_price")),
                "bid_qty": _f(leg.get("top_bid_quantity")), "ask_qty": _f(leg.get("top_ask_quantity")),
                "prev_close": _f(leg.get("previous_close_price")),
                "security_id": leg.get("security_id"),
            })
    rows.sort(key=lambda r: (r["strike"], r["option_type"]))
    return {"spot": spot, "expiry": expiry, "rows": rows}


def _f(x):
    try:
        return float(x) if x not in (None, "") else None
    except (TypeError, ValueError):
        return None
