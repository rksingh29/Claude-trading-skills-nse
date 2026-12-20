"""Pure-python indicators on lists of floats (oldest first). No numpy needed.

Every function returns a list the same length as its input, with None where
there is not enough history yet, unless the docstring says otherwise.
"""
from __future__ import annotations

import math
from typing import Sequence

Num = float | None


def sma(xs: Sequence[float], n: int) -> list[Num]:
    out: list[Num] = [None] * len(xs)
    s = 0.0
    for i, x in enumerate(xs):
        s += x
        if i >= n:
            s -= xs[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def ema(xs: Sequence[float], n: int) -> list[Num]:
    out: list[Num] = [None] * len(xs)
    if len(xs) < n:
        return out
    k = 2.0 / (n + 1)
    e = sum(xs[:n]) / n
    out[n - 1] = e
    for i in range(n, len(xs)):
        e = xs[i] * k + e * (1 - k)
        out[i] = e
    return out


def pct_change(xs: Sequence[float], n: int = 1) -> list[Num]:
    return [None if i < n or not xs[i - n] else (xs[i] / xs[i - n] - 1) * 100 for i in range(len(xs))]


def rsi(xs: Sequence[float], n: int = 14) -> list[Num]:
    """Wilder RSI."""
    out: list[Num] = [None] * len(xs)
    if len(xs) <= n:
        return out
    gains = losses = 0.0
    for i in range(1, n + 1):
        d = xs[i] - xs[i - 1]
        gains += max(d, 0); losses += max(-d, 0)
    ag, al = gains / n, losses / n
    out[n] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(n + 1, len(xs)):
        d = xs[i] - xs[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def atr(highs, lows, closes, n: int = 14) -> list[Num]:
    tr = []
    for i in range(len(closes)):
        if i == 0:
            tr.append(highs[i] - lows[i])
        else:
            pc = closes[i - 1]
            tr.append(max(highs[i] - lows[i], abs(highs[i] - pc), abs(lows[i] - pc)))
    out: list[Num] = [None] * len(closes)
    if len(tr) < n:
        return out
    a = sum(tr[:n]) / n
    out[n - 1] = a
    for i in range(n, len(tr)):
        a = (a * (n - 1) + tr[i]) / n
        out[i] = a
    return out


def realized_vol(closes: Sequence[float], n: int = 20, periods: int = 252) -> list[Num]:
    """Annualised close-to-close volatility in percent."""
    lr = [None] + [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    out: list[Num] = [None] * len(closes)
    for i in range(n, len(closes)):
        w = lr[i - n + 1:i + 1]
        m = sum(w) / n
        var = sum((x - m) ** 2 for x in w) / (n - 1)
        out[i] = math.sqrt(var * periods) * 100
    return out


def rolling_max(xs, n) -> list[Num]:
    return [max(xs[i - n + 1:i + 1]) if i >= n - 1 else None for i in range(len(xs))]


def rolling_min(xs, n) -> list[Num]:
    return [min(xs[i - n + 1:i + 1]) if i >= n - 1 else None for i in range(len(xs))]


def percentile_rank(history: Sequence[float], value: float) -> float:
    """Share of history at or below value, 0-100. Not a list."""
    h = [x for x in history if x is not None]
    if not h:
        return float("nan")
    return 100.0 * sum(1 for x in h if x <= value) / len(h)


def slope_pct(xs: Sequence[Num], n: int) -> float | None:
    """Percent change of a series over its last n points (e.g. a moving average's slope)."""
    if len(xs) <= n or xs[-1] is None or xs[-1 - n] in (None, 0):
        return None
    return (xs[-1] / xs[-1 - n] - 1) * 100


def last(xs):
    return xs[-1] if xs else None
