"""Order flow from what Dhan's REST API offers: the order book and 1-minute bars.

Dhan's REST API has no tick-by-tick trades, so true volume delta (trades at the ask minus trades at the
bid) is estimated from 1-minute bars: each bar's volume is split by where it closed in its range
(close at the high = all buying, at the low = all selling). That is the usual bar-based approximation.

Inputs are plain dicts, so everything here is testable offline:
  quote  Dhan /marketfeed/quote item: buy_quantity, sell_quantity, depth {buy: [...], sell: [...]}, volume, oi
  bars   [{datetime, open, high, low, close, volume, oi}], today's 1-minute bars, oldest first
"""
from __future__ import annotations


def _f(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def book(quote: dict) -> dict:
    """Bid/ask pressure from the order book."""
    depth = quote.get("depth") or {}
    bids = [l for l in depth.get("buy") or [] if _f(l.get("price")) > 0]
    asks = [l for l in depth.get("sell") or [] if _f(l.get("price")) > 0]
    b5, a5 = sum(_f(l.get("quantity")) for l in bids), sum(_f(l.get("quantity")) for l in asks)
    tb, ts = _f(quote.get("buy_quantity")), _f(quote.get("sell_quantity"))
    out = {"total_buy_qty": tb, "total_sell_qty": ts,
           "queue_imbalance": round((tb - ts) / (tb + ts), 3) if tb + ts else None,
           "depth5_buy_qty": b5, "depth5_sell_qty": a5,
           "depth5_imbalance": round((b5 - a5) / (b5 + a5), 3) if b5 + a5 else None}
    if bids and asks:
        bb, ba = _f(bids[0]["price"]), _f(asks[0]["price"])
        mid = (bb + ba) / 2
        out.update(best_bid=bb, best_ask=ba, spread=round(ba - bb, 2),
                   spread_bps=round(10000 * (ba - bb) / mid, 1) if mid else None)
    return out


def bar_delta(bars: list[dict], minutes: int = 15) -> dict:
    """Estimated volume delta over the last `minutes` 1-minute bars, plus VWAP and OI change."""
    if not bars:
        return {"bars": 0}
    recent = bars[-minutes:]
    prev_close = _f(bars[-minutes - 1]["close"]) if len(bars) > minutes else _f(recent[0]["open"])
    delta = vol = 0.0
    for b in recent:
        h, l, c, v = _f(b["high"]), _f(b["low"]), _f(b["close"]), _f(b.get("volume"))
        w = (2 * c - h - l) / (h - l) if h > l else (1.0 if c > prev_close else -1.0 if c < prev_close else 0.0)
        delta += w * v
        vol += v
        prev_close = c
    pv = sum((_f(b["high"]) + _f(b["low"]) + _f(b["close"])) / 3 * _f(b.get("volume")) for b in bars)
    tv = sum(_f(b.get("volume")) for b in bars)
    last = _f(bars[-1]["close"])
    out = {"bars": len(recent), "volume": vol, "est_delta": round(delta), "delta_ratio": round(delta / vol, 3) if vol else None,
           "price_change": round(last - _f(recent[0]["open"]), 2), "last": last}
    if tv:
        out["vwap"] = round(pv / tv, 2)
        out["vs_vwap"] = "above" if last > out["vwap"] else "below" if last < out["vwap"] else "at"
    ois = [b.get("oi") for b in recent if b.get("oi") not in (None, 0, "")]
    if len(ois) >= 2:
        d_oi = _f(ois[-1]) - _f(ois[0])
        out["oi_change"] = d_oi
        dp = out["price_change"]
        out["oi_read"] = ("Long build-up" if dp > 0 and d_oi > 0 else "Short build-up" if dp < 0 and d_oi > 0
                          else "Short covering" if dp > 0 and d_oi < 0 else "Long unwinding" if dp < 0 and d_oi < 0
                          else "Neutral")
    return out


def verdict(side: str, bk: dict, fl: dict, delta_th: float = 0.1, book_th: float = 0.15) -> dict:
    """CONFIRMS / NEUTRAL / AGAINST for a long or short signal, with the reasons."""
    sgn = 1 if side == "long" else -1
    score, why = 0.0, []
    dr = fl.get("delta_ratio")
    if dr is not None:
        if sgn * dr >= delta_th:
            score += 1; why.append(f"volume delta {dr:+.0%} of volume backs the {side}")
        elif sgn * dr <= -delta_th:
            score -= 1; why.append(f"volume delta {dr:+.0%} of volume runs against the {side}")
        else:
            why.append(f"volume delta {dr:+.0%}: no clear side")
    if fl.get("vs_vwap") in ("above", "below"):
        good = (fl["vs_vwap"] == "above") == (side == "long")
        score += 1 if good else -1
        why.append(f"price {fl['vs_vwap']} VWAP {fl.get('vwap')}")
    oi = fl.get("oi_read")
    if oi:
        if oi == ("Long build-up" if side == "long" else "Short build-up"):
            score += 1; why.append(f"OI: {oi.lower()} (fresh positions with the move)")
        elif oi == ("Short build-up" if side == "long" else "Long build-up"):
            score -= 1; why.append(f"OI: {oi.lower()} (fresh positions against the move)")
        else:
            why.append(f"OI: {oi.lower()} (covering/unwinding, weaker follow-through)")
    qi = bk.get("queue_imbalance")
    if qi is not None:
        # resting orders can be pulled, so the book counts half as much as traded volume
        if sgn * qi >= book_th:
            score += 0.5; why.append(f"order book leans {side} ({qi:+.0%} buy vs sell quantity)")
        elif sgn * qi <= -book_th:
            score -= 0.5; why.append(f"order book leans against ({qi:+.0%} buy vs sell quantity)")
    if bk.get("spread_bps") is not None and bk["spread_bps"] > 15:
        why.append(f"wide spread {bk['spread']} ({bk['spread_bps']} bps): expect slippage")
    v = "CONFIRMS" if score >= 1.5 else "AGAINST" if score <= -1 else "NEUTRAL"
    return {"verdict": v, "score": score, "why": why}
