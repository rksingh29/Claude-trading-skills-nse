#!/usr/bin/env python3
"""Size NSE positions so each carries the same volatility (risk parity by volatility).

  voltarget.py --symbols RELIANCE,TCS,HDFCBANK --capital 1000000 --target-vol 10
  voltarget.py --symbols NIFTY,BANKNIFTY --capital 2000000 --target-vol 15 --futures
  voltarget.py --symbols ... --portfolio-vol 12 --data-dir candles/ --no-dhan --json

Per position: notional = capital x (target_vol / asset_vol) / N  (or without /N with --per-position)
Asset vol = max(20-day, 60-day, EWMA lambda 0.94) realised vol, annualised:
the conservative choice, so a calm month doesn't oversize. For Nifty, India VIX
can stand in (--use-vix). --futures converts notional to lots (index lots built in,
stock lots from the instrument master or --lot SYMBOL=QTY).
With --portfolio-vol, positions are scaled so the whole book (using 120-day
correlations) hits that volatility instead.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import contracts, indicators as I, instruments, market as M  # noqa: E402


def ewma_vol(c: list[float], lam: float = 0.94) -> float:
    r = [math.log(c[i] / c[i - 1]) for i in range(1, len(c))]
    v = r[0] ** 2
    for x in r[1:]:
        v = lam * v + (1 - lam) * x * x
    return math.sqrt(v * 252) * 100


def corr(a: list[float], b: list[float]) -> float:
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    va = math.sqrt(sum((x - ma) ** 2 for x in a)); vb = math.sqrt(sum((y - mb) ** 2 for y in b))
    return cov / (va * vb) if va and vb else 0.0


def lot_for(sym, master, overrides) -> int | None:
    if sym in overrides:
        return overrides[sym]
    try:
        return contracts.spec(sym).lot_size
    except KeyError:
        pass
    return instruments.fno_lot_size(sym, master) if master else None


def run(a) -> dict:
    syms = [s.strip().upper() for s in a.symbols.split(",") if s.strip()]
    src = M.source_from_args(a, need_master=a.futures)
    overrides = {k.upper(): int(v) for k, v in (x.split("=") for x in a.lot.split(","))} if a.lot else {}
    data, rows_out = {}, []
    for s in syms:
        r = src.daily(s, days=200)
        if len(r) < 61:
            raise SystemExit(f"ERROR: {s}: need 61+ sessions, got {len(r)}")
        data[s] = r
    vix = None
    if a.use_vix:
        try:
            vix = M.closes(src.daily("INDIA VIX", days=10))[-1]
        except Exception as e:
            src.notes.append(f"India VIX unavailable ({e.__class__.__name__})")
    n = len(syms)
    for s in syms:
        c = M.closes(data[s])
        v20, v60 = I.realized_vol(c, 20)[-1], I.realized_vol(c, 60)[-1]
        ve = ewma_vol(c[-120:])
        used = max(v20, v60, ve)
        src_v = "max(20d, 60d, EWMA)"
        if vix and M.canonical(s) == "NIFTY 50":
            used, src_v = max(used, vix), "max(realised, India VIX)"
        share = 1.0 if a.per_position else 1.0 / n
        notional = a.capital * share * a.target_vol / used
        if a.max_leverage:
            notional = min(notional, a.capital * share * a.max_leverage)
        px = c[-1]
        rec = {"symbol": s, "price": round(px, 2), "vol_20d": round(v20, 1), "vol_60d": round(v60, 1), "vol_ewma": round(ve, 1),
               "vol_used": round(used, 1), "vol_source": src_v, "notional_rs": round(notional),
               "daily_1sd_rs": round(notional * used / 100 / math.sqrt(252))}
        if a.futures:
            lot = lot_for(s, src.master_rows, overrides)
            if lot:
                rec["lot_size"] = lot
                rec["lots"] = math.floor(notional / (lot * px))
                rec["lot_notional_rs"] = round(lot * px)
                if rec["lots"] == 0:
                    rec["note"] = f"one lot (Rs {lot * px:,.0f}) is above the vol-targeted notional"
            else:
                rec["note"] = "lot size unknown; pass --lot SYMBOL=QTY"
        else:
            rec["shares"] = math.floor(notional / px)
        rows_out.append(rec)
    # portfolio vol with correlations
    dates, cl = M.align({s: data[s] for s in syms})
    rets = {s: [math.log(cl[s][i] / cl[s][i - 1]) for i in range(max(1, len(dates) - 120), len(dates))] for s in syms}
    w = {r["symbol"]: r["notional_rs"] for r in rows_out}
    var = 0.0
    for x in syms:
        for y in syms:
            vx = next(r["vol_used"] for r in rows_out if r["symbol"] == x) / 100
            vy = next(r["vol_used"] for r in rows_out if r["symbol"] == y) / 100
            var += w[x] * w[y] * vx * vy * (1.0 if x == y else corr(rets[x], rets[y]))
    pvol = 100 * math.sqrt(var) / a.capital if a.capital else 0
    scale = None
    if a.portfolio_vol and pvol:
        scale = a.portfolio_vol / pvol
        for r in rows_out:
            r["notional_rs"] = round(r["notional_rs"] * scale)
            r["daily_1sd_rs"] = round(r["daily_1sd_rs"] * scale)
            if "shares" in r:
                r["shares"] = math.floor(r["notional_rs"] / r["price"])
            if "lots" in r:
                r["lots"] = math.floor(r["notional_rs"] / r["lot_notional_rs"])
        pvol = a.portfolio_vol
    return {"capital": a.capital, "target_vol": a.target_vol, "positions": rows_out,
            "gross_notional_rs": sum(r["notional_rs"] for r in rows_out),
            "portfolio_vol_pct": round(pvol, 2), "scaled_by": round(scale, 3) if scale else None, "notes": src.notes}


def to_markdown(d: dict) -> str:
    fut = any("lots" in r or "lot_size" in r for r in d["positions"])
    L = [f"## Volatility-targeted sizes: capital Rs {d['capital']:,.0f}, target {d['target_vol']}% per position",
         f"Gross notional Rs {d['gross_notional_rs']:,.0f}; estimated portfolio volatility {d['portfolio_vol_pct']}% a year"
         + (f" (scaled x{d['scaled_by']} to hit the portfolio target)" if d["scaled_by"] else "") + ".", "",
         "| Symbol | Price | Vol 20d | Vol 60d | EWMA | Used | Notional Rs | " + ("Lots | Lot Rs" if fut else "Shares") + " | 1-SD day Rs |",
         "|---|---|---|---|---|---|---|---|" + ("---|" if fut else "") + "---|"]
    for r in d["positions"]:
        size = f"{r.get('lots', '-')} | {r.get('lot_notional_rs', 0):,}" if fut else f"{r['shares']}"
        L.append(f"| {r['symbol']} | {r['price']:,.2f} | {r['vol_20d']} | {r['vol_60d']} | {r['vol_ewma']} | {r['vol_used']} | "
                 f"{r['notional_rs']:,} | {size} | {r['daily_1sd_rs']:,} |")
    notes = [f"{r['symbol']}: {r['note']}" for r in d["positions"] if r.get("note")]
    if notes or d["notes"]:
        L += [""] + [f"- {n}" for n in notes + d["notes"]]
    L.append("\nRe-size when volatility changes by more than about 25%, not every day.")
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--symbols", required=True)
    p.add_argument("--capital", type=float, required=True)
    p.add_argument("--target-vol", type=float, default=10.0, help="annualised %% per position")
    p.add_argument("--portfolio-vol", type=float, help="scale the book to this annualised %%")
    p.add_argument("--per-position", action="store_true", help="don't divide capital by the number of positions")
    p.add_argument("--max-leverage", type=float, default=1.0, help="cap notional at this x capital share (0 = no cap)")
    p.add_argument("--futures", action="store_true")
    p.add_argument("--lot", help="SYMBOL=QTY,... lot-size overrides")
    p.add_argument("--use-vix", action="store_true")
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
