#!/usr/bin/env python3
"""Intraday OI build-up on index futures, and strike-wise OI build-up from option chains.

  oi_monitor.py futures --underlying NIFTY --interval 5           # Dhan intraday candles with OI
  oi_monitor.py futures --csv nifty_fut_5m.csv                    # datetime,open,high,low,close,volume,oi
  oi_monitor.py chain --chain now.csv                             # vs previous day's close OI (Dhan prev_oi)
  oi_monitor.py chain --chain now.csv --before 0930.csv           # vs an earlier snapshot today

Price and OI together:
  price up,   OI up   -> Long build-up       (fresh longs)
  price down, OI up   -> Short build-up      (fresh shorts; for options = writing)
  price up,   OI down -> Short covering
  price down, OI down -> Long unwinding
Moves smaller than --min-price-pct / --min-oi-pct are "Neutral".
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import io, market as M  # noqa: E402
from nse_core.timeutil import now_ist, parse_date  # noqa: E402


def classify(dp_pct: float, doi_pct: float, min_p: float, min_oi: float) -> str:
    if abs(doi_pct) < min_oi or abs(dp_pct) < min_p:
        return "Neutral"
    if dp_pct > 0:
        return "Long build-up" if doi_pct > 0 else "Short covering"
    return "Short build-up" if doi_pct > 0 else "Long unwinding"


# ---- futures ---------------------------------------------------------------------
def futures_rows(a) -> tuple[list[dict], str]:
    if a.csv:
        raw = io.read_csv(a.csv)
        tcol = next(k for k in raw[0] if k.lower() in ("datetime", "timestamp", "time", "date"))
        rows = []
        for x in sorted(raw, key=lambda z: z[tcol]):
            def f(k):
                v = x.get(k) or x.get(k.upper()) or x.get(k.capitalize())
                return float(str(v).replace(",", "")) if v not in (None, "") else None
            rows.append({"datetime": x[tcol], "close": f("close"), "oi": f("oi") or f("open_interest"),
                         "volume": f("volume") or 0})
        return rows, Path(a.csv).name
    from nse_core.dhan_client import DhanClient, DhanError
    rows_m, _ = M.ensure_master(a.scrip_master)
    today = parse_date(a.date) if a.date else now_ist().date()
    fut = M.nearest_future(a.underlying, rows_m, today)
    try:
        c = DhanClient()
        got = c.intraday(fut["security_id"], fut.get("segment", "NSE_FNO"), "FUTIDX", today.isoformat(),
                         (today + timedelta(days=1)).isoformat(), interval=a.interval, oi=True)
    except DhanError as e:
        raise SystemExit(f"ERROR: {e}")
    return got, f"{fut['symbol']} (expiry {fut['expiry']})"


def futures_report(rows: list[dict], label: str, a) -> dict:
    rows = [r for r in rows if r.get("close") is not None and r.get("oi") is not None]
    if len(rows) < 2:
        raise SystemExit("ERROR: need at least 2 bars with OI. Dhan returns OI for derivatives only (oi=true).")
    bars = []
    for p, r in zip(rows, rows[1:]):
        dp = (r["close"] / p["close"] - 1) * 100
        doi = (r["oi"] / p["oi"] - 1) * 100 if p["oi"] else 0
        bars.append({"time": str(r["datetime"])[11:16] or str(r["datetime"]), "close": r["close"], "oi": r["oi"],
                     "price_chg_pct": round(dp, 3), "oi_chg_pct": round(doi, 2), "oi_chg": r["oi"] - p["oi"],
                     "signal": classify(dp, doi, a.min_price_pct, a.min_oi_pct)})
    first, last = rows[0], rows[-1]
    dp = (last["close"] / first["close"] - 1) * 100
    doi = (last["oi"] / first["oi"] - 1) * 100 if first["oi"] else 0
    tally = {}
    for b in bars:
        tally[b["signal"]] = tally.get(b["signal"], 0) + 1
    k = min(a.window, len(rows) - 1)
    base = rows[-1 - k]
    wp = (last["close"] / base["close"] - 1) * 100
    woi = (last["oi"] / base["oi"] - 1) * 100 if base["oi"] else 0
    return {"mode": "futures", "contract": label, "bars": len(bars), "from": str(first["datetime"]), "to": str(last["datetime"]),
            "session": {"price_chg_pct": round(dp, 2), "oi_chg_pct": round(doi, 2), "oi_chg": last["oi"] - first["oi"],
                        "signal": classify(dp, doi, a.min_price_pct / 2, a.min_oi_pct / 2)},
            "recent": {"bars": k, "price_chg_pct": round(wp, 2), "oi_chg_pct": round(woi, 2),
                       "signal": classify(wp, woi, a.min_price_pct / 2, a.min_oi_pct / 2)},
            "tally": tally, "last_bars": bars[-a.show:]}


# ---- chain -----------------------------------------------------------------------
def chain_report(a) -> dict:
    now = io.load_chain(a.chain)
    before = io.load_chain(a.before) if a.before else None
    prev = {}
    if before:
        prev = {(r["strike"], r["option_type"]): r for r in before["rows"]}
    spot = now["spot"]
    strikes = sorted({r["strike"] for r in now["rows"]})
    atm = min(strikes, key=lambda s: abs(s - spot)) if spot else strikes[len(strikes) // 2]
    near = set(sorted(strikes, key=lambda s: abs(s - atm))[:2 * a.strikes + 1])
    out_rows = []
    for r in now["rows"]:
        if r["strike"] not in near:
            continue
        if before:
            p = prev.get((r["strike"], r["option_type"]))
            p_oi, p_px = (p or {}).get("oi"), (p or {}).get("ltp")
        else:
            p_oi, p_px = r.get("prev_oi"), r.get("prev_close")
        if not p_oi or not p_px or r.get("oi") is None or r.get("ltp") is None:
            continue
        dp = (r["ltp"] / p_px - 1) * 100
        doi = (r["oi"] / p_oi - 1) * 100
        sig = classify(dp, doi, a.min_price_pct * 10, a.min_oi_pct)  # option premiums move ~10x the index
        if sig == "Short build-up":
            sig = "Writing (short build-up)"
        out_rows.append({"strike": r["strike"], "type": r["option_type"], "ltp": r["ltp"], "oi": r["oi"],
                         "oi_chg": r["oi"] - p_oi, "oi_chg_pct": round(doi, 1), "price_chg_pct": round(dp, 1), "signal": sig})
    out_rows.sort(key=lambda x: (x["strike"], x["type"]))
    def top(t, key):
        xs = [x for x in out_rows if x["type"] == t]
        return sorted(xs, key=lambda x: -x[key])[:3]
    ce_add = sum(x["oi_chg"] for x in out_rows if x["type"] == "CE")
    pe_add = sum(x["oi_chg"] for x in out_rows if x["type"] == "PE")
    ce_oi = sum(x["oi"] for x in out_rows if x["type"] == "CE")
    pe_oi = sum(x["oi"] for x in out_rows if x["type"] == "PE")
    call_writing = [x for x in out_rows if x["type"] == "CE" and x["signal"].startswith("Writing")]
    put_writing = [x for x in out_rows if x["type"] == "PE" and x["signal"].startswith("Writing")]
    read = []
    if pe_add > 0 and pe_add > 1.5 * max(ce_add, 0):
        read.append("Put writers adding more than call writers: supports the downside (bullish-to-range bias)")
    elif ce_add > 0 and ce_add > 1.5 * max(pe_add, 0):
        read.append("Call writers adding more than put writers: caps the upside (bearish-to-range bias)")
    else:
        read.append("Call and put OI additions are balanced: range-bound read")
    if call_writing:
        read.append(f"Heaviest call writing at {max(call_writing, key=lambda x: x['oi_chg'])['strike']:.0f} (likely resistance)")
    if put_writing:
        read.append(f"Heaviest put writing at {max(put_writing, key=lambda x: x['oi_chg'])['strike']:.0f} (likely support)")
    return {"mode": "chain", "spot": spot, "expiry": now.get("expiry"), "atm": atm,
            "compared_to": Path(a.before).name if a.before else "previous day close (prev_oi)",
            "ce_oi_added": ce_add, "pe_oi_added": pe_add,
            "pcr_near_atm": round(pe_oi / ce_oi, 2) if ce_oi else None,
            "pcr_change_basis": round(pe_add / ce_add, 2) if ce_add > 0 else None,
            "top_call_oi_add": top("CE", "oi_chg"), "top_put_oi_add": top("PE", "oi_chg"),
            "read": read, "rows": out_rows}


def md_futures(d: dict) -> str:
    s, r = d["session"], d["recent"]
    L = [f"## {d['contract']}: session **{s['signal']}** (price {s['price_chg_pct']:+}%, OI {s['oi_chg_pct']:+}%)",
         f"Last {r['bars']} bars: **{r['signal']}** (price {r['price_chg_pct']:+}%, OI {r['oi_chg_pct']:+}%). "
         f"Bars {d['from']} to {d['to']}.", "",
         "Bar count: " + ", ".join(f"{k} {v}" for k, v in sorted(d["tally"].items(), key=lambda x: -x[1])), "",
         "| Time | Close | Price % | OI | OI chg | Signal |", "|---|---|---|---|---|---|"]
    for b in d["last_bars"]:
        L.append(f"| {b['time']} | {b['close']:,.2f} | {b['price_chg_pct']:+} | {b['oi']:,.0f} | {b['oi_chg']:+,.0f} | {b['signal']} |")
    return "\n".join(L)


def md_chain(d: dict) -> str:
    L = [f"## Option OI build-up, expiry {d['expiry']}, spot {d['spot']}, vs {d['compared_to']}", ""]
    L += [f"- {x}" for x in d["read"]]
    L.append(f"- OI added near ATM: calls {d['ce_oi_added']:+,.0f}, puts {d['pe_oi_added']:+,.0f}; PCR near ATM {d['pcr_near_atm']}")
    L += ["", "| Strike | Type | LTP | Price % | OI | OI chg | Signal |", "|---|---|---|---|---|---|---|"]
    for x in d["rows"]:
        mark = " (ATM)" if x["strike"] == d["atm"] else ""
        L.append(f"| {x['strike']:.0f}{mark} | {x['type']} | {x['ltp']} | {x['price_chg_pct']:+} | {x['oi']:,.0f} | "
                 f"{x['oi_chg']:+,.0f} | {x['signal']} |")
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="mode", required=True)
    f = sub.add_parser("futures")
    f.add_argument("--underlying", default="NIFTY"); f.add_argument("--interval", type=int, default=5)
    f.add_argument("--csv"); f.add_argument("--scrip-master"); f.add_argument("--date")
    f.add_argument("--window", type=int, default=6, help="bars in the 'recent' read")
    f.add_argument("--show", type=int, default=12)
    c = sub.add_parser("chain")
    c.add_argument("--chain", required=True); c.add_argument("--before")
    c.add_argument("--strikes", type=int, default=8, help="strikes either side of ATM")
    for sp in (f, c):
        sp.add_argument("--min-price-pct", type=float, default=0.05)
        sp.add_argument("--min-oi-pct", type=float, default=0.3)
        sp.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if a.mode == "futures":
        rows, label = futures_rows(a)
        d = futures_report(rows, label, a)
        print(json.dumps(d, indent=2, default=str) if a.json else md_futures(d))
    else:
        d = chain_report(a)
        print(json.dumps(d, indent=2, default=str) if a.json else md_chain(d))


if __name__ == "__main__":
    main()
