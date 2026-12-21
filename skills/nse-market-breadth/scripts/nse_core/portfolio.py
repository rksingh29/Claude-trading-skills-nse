"""Read-only Dhan portfolio: positions, holdings, fund limits and today's trades.

Normalises Dhan v2 GET /positions, /holdings, /fundlimit and /trades into
plain rows, and turns them into the inputs other skills already read:
  - exit-manager positions.json      (to_exit_positions)
  - journal reconciliation           (reconcile)
  - today's broker P&L               (day_pnl)
Nothing here places, changes or cancels an order.
"""
from __future__ import annotations

import re
from datetime import datetime

from . import journal as J
from .timeutil import IST, now_ist

INTRADAY_PRODUCTS = {"INTRADAY", "MIS", "BO", "CO"}


def _f(x, default=0.0):
    try:
        return float(x) if x not in (None, "") else default
    except (TypeError, ValueError):
        return default


def _rows(data) -> list[dict]:
    if isinstance(data, dict):
        data = data.get("data", data)
    if isinstance(data, dict):
        data = [data]
    return [r for r in (data or []) if isinstance(r, dict)]


def _instrument(seg: str, opt: str | None, expiry) -> str:
    if seg.endswith("_FNO") or seg.endswith("_COMM") or seg.endswith("_CURRENCY"):
        return "option" if opt in ("CALL", "PUT", "CE", "PE") else "future"
    return "equity"


def normalise_positions(data) -> list[dict]:
    out = []
    for r in _rows(data):
        seg = str(r.get("exchangeSegment", ""))
        opt = r.get("drvOptionType")
        opt = {"CALL": "CE", "PUT": "PE"}.get(str(opt).upper(), opt) if opt not in (None, "", "NA") else None
        expiry = r.get("drvExpiryDate")
        expiry = str(expiry)[:10] if expiry not in (None, "", "0001-01-01", "NA") else None
        net = int(_f(r.get("netQty")))
        side = "long" if net > 0 else "short" if net < 0 else "flat"
        entry = _f(r.get("buyAvg")) if net > 0 else _f(r.get("sellAvg")) if net < 0 else None
        prod = str(r.get("productType", "")).upper()
        out.append({
            "security_id": str(r.get("securityId", "")), "symbol": r.get("tradingSymbol"), "segment": seg,
            "product": prod, "position_type": r.get("positionType"), "instrument": _instrument(seg, opt, expiry),
            "option_type": opt, "strike": _f(r.get("drvStrikePrice"), None) or None, "expiry": expiry,
            "net_qty": net, "side": side, "entry": entry,
            "buy_qty": int(_f(r.get("buyQty"))), "buy_avg": _f(r.get("buyAvg")),
            "sell_qty": int(_f(r.get("sellQty"))), "sell_avg": _f(r.get("sellAvg")),
            "realized_pnl": round(_f(r.get("realizedProfit")), 2),
            "unrealized_pnl": round(_f(r.get("unrealizedProfit")), 2),
            "multiplier": _f(r.get("multiplier"), 1.0) or 1.0, "intraday": prod in INTRADAY_PRODUCTS,
        })
    return out


def normalise_holdings(data) -> list[dict]:
    out = []
    for r in _rows(data):
        qty = int(_f(r.get("totalQty")))
        avg, ltp = _f(r.get("avgCostPrice")), _f(r.get("lastTradedPrice"))
        out.append({"symbol": r.get("tradingSymbol"), "security_id": str(r.get("securityId", "")),
                    "isin": r.get("isin"), "exchange": r.get("exchange"), "qty": qty,
                    "available_qty": int(_f(r.get("availableQty"))), "t1_qty": int(_f(r.get("t1Qty"))),
                    "avg_cost": avg, "ltp": ltp, "value": round(qty * ltp, 2),
                    "pnl": round(qty * (ltp - avg), 2), "pnl_pct": round(100 * (ltp / avg - 1), 2) if avg else None})
    return out


def normalise_funds(data) -> dict:
    d = data.get("data", data) if isinstance(data, dict) else {}
    # Dhan spells it "availabelBalance"; accept the correct spelling too.
    avail = d.get("availabelBalance", d.get("availableBalance"))
    return {"available": _f(avail), "sod_limit": _f(d.get("sodLimit")),
            "collateral": _f(d.get("collateralAmount")), "receivable": _f(d.get("receiveableAmount")),
            "utilized": _f(d.get("utilizedAmount")), "blocked_payout": _f(d.get("blockedPayoutAmount")),
            "withdrawable": _f(d.get("withdrawableBalance"))}


def normalise_trades(data) -> list[dict]:
    out = []
    for r in _rows(data):
        opt = r.get("drvOptionType")
        out.append({"order_id": r.get("orderId"), "trade_id": r.get("exchangeTradeId"),
                    "security_id": str(r.get("securityId", "")), "symbol": r.get("tradingSymbol"),
                    "segment": r.get("exchangeSegment"), "product": r.get("productType"),
                    "side": str(r.get("transactionType", "")).upper(), "qty": int(_f(r.get("tradedQuantity"))),
                    "price": _f(r.get("tradedPrice")),
                    "time": r.get("exchangeTime") or r.get("updateTime") or r.get("createTime"),
                    "option_type": {"CALL": "CE", "PUT": "PE"}.get(str(opt).upper()) if opt else None,
                    "strike": _f(r.get("drvStrikePrice"), None) or None,
                    "expiry": str(r.get("drvExpiryDate"))[:10] if r.get("drvExpiryDate") else None})
    return out


def fetch(client, what=("positions", "holdings", "funds", "trades")) -> dict:
    """Call the read-only endpoints. `client` is a DhanClient."""
    out = {}
    if "positions" in what:
        out["positions"] = normalise_positions(client.get("/positions"))
    if "holdings" in what:
        try:
            out["holdings"] = normalise_holdings(client.get("/holdings"))
        except Exception as e:  # Dhan returns an error when there are no holdings
            out["holdings"], out["holdings_note"] = [], str(e)
    if "funds" in what:
        out["funds"] = normalise_funds(client.get("/fundlimit"))
    if "trades" in what:
        out["trades"] = normalise_trades(client.get("/trades"))
    return out


def day_pnl(positions: list[dict]) -> dict:
    real = sum(p["realized_pnl"] for p in positions)
    unreal = sum(p["unrealized_pnl"] for p in positions)
    return {"realized_rs": round(real, 2), "unrealized_rs": round(unreal, 2), "total_rs": round(real + unreal, 2),
            "open_positions": sum(1 for p in positions if p["net_qty"]),
            "note": "gross of charges, as Dhan reports it"}


def contract_key(name: str, instrument: str | None = None) -> tuple:
    """Loose match key: (underlying, strike, CE/PE/FUT/EQ), ignoring how the expiry is written.

    "NIFTY-Dec2026-26000-CE" and "NIFTY 22DEC26 26000 CE" give the same key."""
    toks = [t for t in re.split(r"[^A-Z0-9.]+", str(name or "").upper()) if t]
    if not toks:
        return ("", None, None)
    kind = next((t for t in toks if t in ("CE", "PE", "CALL", "PUT")), None)
    kind = {"CALL": "CE", "PUT": "PE"}.get(kind, kind)
    if kind is None:
        kind = "FUT" if ("FUT" in toks or instrument == "future") else "EQ"
    strike = None
    if kind in ("CE", "PE"):
        nums = [float(t) for t in toks[1:] if re.fullmatch(r"\d+(\.\d+)?", t)]
        strike = nums[-1] if nums else None
    return (toks[0], strike, kind)


def _sid_from_tags(row: dict) -> str | None:
    m = re.search(r"sid:(\w+)", str(row.get("tags") or ""))
    return m.group(1) if m else None


def _match(row: dict, p: dict) -> bool:
    sid = _sid_from_tags(row)
    if sid:
        return sid == p["security_id"]
    return contract_key(row.get("contract"), row.get("instrument")) == contract_key(p["symbol"], p["instrument"])


def to_exit_positions(positions: list[dict], journal_rows: list[dict] | None = None,
                      previous: list[dict] | None = None) -> list[dict]:
    """Open broker positions -> nse-exit-manager positions.json.

    Stops and targets don't live at the broker, so they are taken from the
    open journal trade with the same security id or contract name, then from a
    previous positions file (keeping high_water and trailed stops)."""
    prev = {str(p.get("security_id")): p for p in (previous or []) if p.get("security_id")}
    opens = [r for r in (journal_rows or []) if r.get("status") == "open"]
    out = []
    for p in positions:
        if not p["net_qty"]:
            continue
        sid = p["security_id"]
        jr = next((r for r in opens if _match(r, p)), None)
        pos = {"id": (jr or {}).get("id") or f"dhan-{sid}", "contract": p["symbol"], "instrument": p["instrument"],
               "side": p["side"], "qty": abs(p["net_qty"]), "entry": p["entry"], "security_id": sid,
               "segment": p["segment"], "intraday": p["intraday"]}
        if p["expiry"]:
            pos["expiry"] = p["expiry"]
        if jr:
            for k in ("stop", "target"):
                v = J.fnum(jr.get(k))
                if v is not None:
                    pos[k] = v
            if jr.get("opened_at"):
                pos["entry_time"] = str(jr["opened_at"])[:16]
        old = prev.get(sid)
        if old:
            for k in ("stop", "target", "high_water", "trail_pct", "trail_after_pct", "max_hold_minutes",
                      "spot_invalidation", "entry_time"):
                if old.get(k) is not None:
                    pos[k] = old[k]
        if pos.get("stop") is None:
            pos["needs_stop"] = True
        out.append(pos)
    return out


def reconcile(positions: list[dict], trades: list[dict], journal_rows: list[dict]) -> dict:
    """Compare broker positions with the journal.

    unlogged:        open at Dhan, no open journal trade -> log it with nse-trade-journal add
    closed_at_broker: open in the journal, flat at Dhan  -> close it with the suggested exit price
    """
    open_j = [r for r in journal_rows if r.get("status") == "open"]
    live = [p for p in positions if p["net_qty"]]
    unlogged, closed, matched = [], [], []
    seen = set()
    for r in open_j:
        p = next((q for q in live if q["security_id"] not in seen and _match(r, q)), None)
        if p:
            matched.append({"journal_id": r["id"], "security_id": p["security_id"], "contract": p["symbol"]})
            seen.add(p["security_id"])
            continue
        flat = next((q for q in positions if not q["net_qty"] and _match(r, q)), None)
        exit_px = None
        if flat:
            exit_side = "SELL" if r.get("side", "long") == "long" else "BUY"
            fills = [t for t in trades if t["security_id"] == flat["security_id"] and t["side"] == exit_side]
            q = sum(t["qty"] for t in fills)
            exit_px = round(sum(t["qty"] * t["price"] for t in fills) / q, 2) if q else (
                (flat["sell_avg"] if exit_side == "SELL" else flat["buy_avg"]) or None)
        closed.append({"journal_id": r["id"], "contract": r.get("contract"), "exit": exit_px,
                       "found_at_broker": bool(flat),
                       "command": (f"journal.py close --id {r['id']} --exit {exit_px} --reason broker"
                                   if exit_px else None)})
    for p in live:
        if p["security_id"] in seen:
            continue
        unlogged.append({"security_id": p["security_id"], "contract": p["symbol"], "instrument": p["instrument"],
                         "side": p["side"], "qty": abs(p["net_qty"]), "entry": p["entry"],
                         "command": (f"journal.py add --underlying {_underlying(p)} --instrument {p['instrument']} "
                                     f"--contract \"{p['symbol']}\" --side {p['side']} --qty {abs(p['net_qty'])} "
                                     f"--entry {p['entry']} --stop <STOP> --tags sid:{p['security_id']}")})
    return {"checked_at": now_ist().isoformat(timespec="seconds"), "matched": matched,
            "unlogged": unlogged, "closed_at_broker": closed,
            "in_sync": not unlogged and not closed}


def _underlying(p: dict) -> str:
    sym = str(p.get("symbol") or "")
    return sym.split("-")[0].split(" ")[0] or sym


def apply_reconcile(rec: dict, journal_rows: list[dict], at: datetime | None = None) -> list[str]:
    """Close journal trades that are flat at the broker (when an exit price is known). Returns ids closed."""
    at = at or datetime.now(IST)
    done = []
    for c in rec["closed_at_broker"]:
        if c["exit"] is None:
            continue
        for r in journal_rows:
            if r["id"] == c["journal_id"] and r.get("status") == "open":
                J.settle(r, float(c["exit"]))
                r["status"], r["closed_at"], r["exit_reason"] = "closed", at.isoformat(timespec="seconds"), "broker"
                done.append(r["id"])
    return done
