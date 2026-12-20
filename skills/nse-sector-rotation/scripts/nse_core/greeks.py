"""Black-Scholes pricing, greeks and implied volatility for European options.

NSE index options are European and cash settled. Index dividends are small
and ignored by default (q=0). The risk-free rate default is a placeholder:
set it to the current 91-day T-bill yield with --rate or $NSE_RISK_FREE.
"""
from __future__ import annotations

import math
import os
from datetime import datetime

from .timeutil import IST, MARKET_CLOSE

SQRT2 = math.sqrt(2.0)


def default_rate() -> float:
    try:
        return float(os.environ.get("NSE_RISK_FREE", "0.06"))
    except ValueError:
        return 0.06


def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / SQRT2))


def _npdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2 * math.pi)


def years_to_expiry(expiry, now: datetime | None = None) -> float:
    """Calendar-time year fraction until 15:30 IST on the expiry date."""
    from .timeutil import parse_date
    now = now or datetime.now(IST)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    exp_dt = datetime.combine(parse_date(expiry), MARKET_CLOSE, tzinfo=IST)
    secs = (exp_dt - now).total_seconds()
    return max(secs, 60.0) / (365.0 * 24 * 3600)


def bs_price(S: float, K: float, T: float, sigma: float, r: float = None, q: float = 0.0,
             opt: str = "CE") -> float:
    r = default_rate() if r is None else r
    opt = opt.upper()
    if T <= 0 or sigma <= 0:
        intrinsic = max(S - K, 0.0) if opt in ("CE", "C", "CALL") else max(K - S, 0.0)
        return intrinsic
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
    d2 = d1 - sigma * math.sqrt(T)
    if opt in ("CE", "C", "CALL"):
        return S * math.exp(-q * T) * _ncdf(d1) - K * math.exp(-r * T) * _ncdf(d2)
    return K * math.exp(-r * T) * _ncdf(-d2) - S * math.exp(-q * T) * _ncdf(-d1)


def bs_greeks(S: float, K: float, T: float, sigma: float, r: float = None, q: float = 0.0,
              opt: str = "CE") -> dict:
    """Delta, gamma, theta (per calendar day), vega (per 1 vol point), rho (per 1%)."""
    r = default_rate() if r is None else r
    call = opt.upper() in ("CE", "C", "CALL")
    T = max(T, 1e-6)
    sigma = max(sigma, 1e-6)
    sqT = math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma ** 2) * T) / (sigma * sqT)
    d2 = d1 - sigma * sqT
    disc_q, disc_r = math.exp(-q * T), math.exp(-r * T)
    gamma = disc_q * _npdf(d1) / (S * sigma * sqT)
    vega = S * disc_q * _npdf(d1) * sqT / 100.0
    if call:
        delta = disc_q * _ncdf(d1)
        theta = (-S * disc_q * _npdf(d1) * sigma / (2 * sqT)
                 - r * K * disc_r * _ncdf(d2) + q * S * disc_q * _ncdf(d1)) / 365.0
        rho = K * T * disc_r * _ncdf(d2) / 100.0
    else:
        delta = -disc_q * _ncdf(-d1)
        theta = (-S * disc_q * _npdf(d1) * sigma / (2 * sqT)
                 + r * K * disc_r * _ncdf(-d2) - q * S * disc_q * _ncdf(-d1)) / 365.0
        rho = -K * T * disc_r * _ncdf(-d2) / 100.0
    return {"delta": delta, "gamma": gamma, "theta": theta, "vega": vega, "rho": rho}


def implied_vol(price: float, S: float, K: float, T: float, r: float = None, q: float = 0.0,
                opt: str = "CE", lo: float = 1e-4, hi: float = 5.0, tol: float = 1e-6) -> float | None:
    """Bisection IV. Returns None when price is below intrinsic or not bracketed."""
    r = default_rate() if r is None else r
    if price <= 0 or T <= 0:
        return None
    f_lo = bs_price(S, K, T, lo, r, q, opt) - price
    f_hi = bs_price(S, K, T, hi, r, q, opt) - price
    if f_lo > 0 or f_hi < 0:
        return None
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        f = bs_price(S, K, T, mid, r, q, opt) - price
        if abs(f) < tol:
            return mid
        if f > 0:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


def prob_above(S: float, level: float, T: float, sigma: float, r: float = None) -> float:
    """Risk-neutral probability that spot ends above `level` at expiry (lognormal)."""
    r = default_rate() if r is None else r
    if T <= 0 or sigma <= 0:
        return 1.0 if S > level else 0.0
    d2 = (math.log(S / level) + (r - 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
    return _ncdf(d2)


def expected_move(S: float, sigma: float, T: float) -> float:
    """One-standard-deviation move in index points over T years."""
    return S * sigma * math.sqrt(T)
