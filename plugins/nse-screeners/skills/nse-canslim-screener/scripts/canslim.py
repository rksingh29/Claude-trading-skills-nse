#!/usr/bin/env python3
"""CAN SLIM screen on NSE stocks using quarterly results the user supplies.

  canslim.py --fundamentals results.csv                     # universe = symbols in the file
  canslim.py --fundamentals results.csv --holdings shp.csv --universe nifty500
  canslim.py --fundamentals results.csv --data-dir candles/ --no-dhan --json

Dhan has no fundamentals. results.csv, one row per stock per quarter:
  symbol, period, eps, sales            (net_profit optional)
period: a quarter-end date (2026-09-30), "Sep 2026", or "Q2FY27".
EPS should be diluted and before exceptional items where you have it.
holdings.csv (optional, NSE shareholding pattern): symbol, period, fii, dii[, promoter] in %.

Letters (pass/fail, N/A when data is missing; the score counts passes):
  C  latest quarter EPS up >= 25% YoY and sales up >= 20% YoY (or EPS growth accelerating)
  A  trailing-4-quarter EPS up >= 25% YoY, with no fall in the prior year either
  N  within 15% of the 52-week high
  S  up-day volume > down-day volume over 50 sessions (accumulation)
  L  RS rating >= 80 within the universe
  I  FII + DII holding up versus the previous quarter
  M  Nifty 500 above its 50-DMA with the 50-DMA above the 200-DMA
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import indicators as I, market as M, screen as S  # noqa: E402
from nse_core.participants import parse_any_date  # noqa: E402

_MON = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_QEND = {1: (6, 30), 2: (9, 30), 3: (12, 31), 4: (3, 31)}


def parse_period(s: str) -> date:
    s = str(s).strip()
    m = re.fullmatch(r"(?i)q([1-4])\s*fy\s*'?(\d{2,4})", s.replace("-", "").replace(" ", ""))
    if m:
        q, fy = int(m.group(1)), int(m.group(2))
        fy = fy + 2000 if fy < 100 else fy
        mo, d = _QEND[q]
        return date(fy if q == 4 else fy - 1, mo, d)
    m = re.fullmatch(r"(?i)([a-z]{3})[a-z]*[\s\-']*(\d{2,4})", s)
    if m and m.group(1).lower() in _MON:
        y = int(m.group(2)); y = y + 2000 if y < 100 else y
        mo = _MON[m.group(1).lower()]
        import calendar
        return date(y, mo, calendar.monthrange(y, mo)[1])
    return parse_any_date(s)


def _num(v):
    try:
        return float(str(v).replace(",", "")) if v not in (None, "", "-") else None
    except ValueError:
        return None


def load_fundamentals(path) -> dict[str, list[dict]]:
    out: dict[str, dict] = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            sym = (r.get("symbol") or "").upper()
            per = r.get("period") or r.get("quarter") or r.get("date")
            if not sym or not per:
                continue
            q = {"period": parse_period(per), "eps": _num(r.get("eps")),
                 "sales": _num(r.get("sales") or r.get("revenue") or r.get("total income")),
                 "net_profit": _num(r.get("net_profit") or r.get("net profit"))}
            out.setdefault(sym, {})[q["period"]] = q
    return {s: [d[k] for k in sorted(d)] for s, d in out.items()}


def load_holdings(path) -> dict[str, list[dict]]:
    out: dict[str, dict] = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            sym = (r.get("symbol") or "").upper()
            if not sym:
                continue
            per = parse_period(r.get("period") or r.get("quarter") or r.get("date"))
            out.setdefault(sym, {})[per] = {"period": per, "fii": _num(r.get("fii") or r.get("fpi")),
                                           "dii": _num(r.get("dii")), "promoter": _num(r.get("promoter"))}
    return {s: [d[k] for k in sorted(d)] for s, d in out.items()}


def growth(new, old):
    if new is None or old is None or old <= 0:
        return None
    return 100 * (new / old - 1)


def yoy_quarter(qs: list[dict], key: str, back: int = 0):
    """YoY growth of quarter -1-back vs the same quarter a year earlier (matched by date)."""
    if len(qs) <= back:
        return None
    cur = qs[-1 - back]
    prev = next((q for q in qs if (cur["period"] - q["period"]).days in range(355, 376)), None)
    return growth(cur.get(key), prev.get(key)) if prev else None


def ttm(qs, end_idx):
    w = qs[end_idx - 3:end_idx + 1] if end_idx >= 3 else None
    if not w or any(q["eps"] is None for q in w):
        return None
    if (w[-1]["period"] - w[0]["period"]).days > 300:
        return None
    return sum(q["eps"] for q in w)


def letters(qs, hold, rows, rs, market_ok, a) -> dict:
    L, why = {}, {}
    g0 = yoy_quarter(qs, "eps")
    s0 = yoy_quarter(qs, "sales")
    g1, g2 = yoy_quarter(qs, "eps", 1), yoy_quarter(qs, "eps", 2)
    if g0 is None:
        L["C"] = None; why["C"] = "need the same quarter a year earlier with positive EPS"
    else:
        accel = g1 is not None and g2 is not None and g0 > g1 > g2
        L["C"] = g0 >= a.min_c and ((s0 is not None and s0 >= a.min_sales) or accel)
        why["C"] = f"EPS {g0:+.0f}% YoY" + (f", sales {s0:+.0f}%" if s0 is not None else "") + (", accelerating" if accel else "")
    n = len(qs) - 1
    t0, t4, t8 = ttm(qs, n), ttm(qs, n - 4), ttm(qs, n - 8)
    ga = growth(t0, t4)
    if ga is None:
        L["A"] = None; why["A"] = "need 8 consecutive quarters with positive TTM EPS a year ago"
    else:
        prior = growth(t4, t8)
        L["A"] = ga >= a.min_a and (prior is None or prior >= 0)
        why["A"] = f"TTM EPS {ga:+.0f}% YoY" + (f" (year before {prior:+.0f}%)" if prior is not None else "")
    if rows:
        c = M.closes(rows)
        hi = max(float(r["high"]) for r in rows[-252:])
        L["N"] = c[-1] >= hi * (1 - a.max_from_high / 100)
        why["N"] = f"{100 * (c[-1] / hi - 1):.1f}% from 52w high"
        up = sum(float(r.get("volume") or 0) for p, r in zip(rows[-51:-1], rows[-50:]) if float(r["close"]) > float(p["close"]))
        dn = sum(float(r.get("volume") or 0) for p, r in zip(rows[-51:-1], rows[-50:]) if float(r["close"]) < float(p["close"]))
        L["S"] = (up / dn >= 1.0) if dn else None
        why["S"] = f"up/down volume {up / dn:.2f}" if dn else "no volume"
    else:
        L["N"] = L["S"] = None
    L["L"] = (rs >= a.min_rs) if rs is not None else None
    why["L"] = f"RS {rs}" if rs is not None else "no price history"
    if hold and len(hold) >= 2 and hold[-1]["fii"] is not None and hold[-1]["dii"] is not None:
        now = hold[-1]["fii"] + hold[-1]["dii"]; before = (hold[-2]["fii"] or 0) + (hold[-2]["dii"] or 0)
        L["I"] = now > before
        why["I"] = f"FII+DII {before:.1f}% → {now:.1f}%"
    else:
        L["I"] = None; why["I"] = "no holdings data"
    L["M"] = market_ok
    return {"letters": L, "why": why, "score": sum(1 for v in L.values() if v),
            "known": sum(1 for v in L.values() if v is not None)}


def run(a) -> dict:
    fund = load_fundamentals(a.fundamentals)
    hold = load_holdings(a.holdings) if a.holdings else {}
    src = M.source_from_args(a, need_master=(a.universe == "fno"))
    if a.universe or a.symbols:
        syms, meta = S.load_symbols(a, src)
    else:
        syms, meta = sorted(fund), {}
    data, missing = S.load_candles(src, syms, days=400, quiet=a.json, min_rows=60)
    ratings = S.rs_ratings({s: M.closes(r) for s, r in data.items()})
    market_ok, mwhy = None, "benchmark unavailable"
    try:
        b = M.closes(src.daily(a.benchmark, days=400))
        s50, s200 = I.sma(b, 50)[-1], I.sma(b, 200)[-1]
        market_ok = bool(s50 and s200 and b[-1] > s50 and s50 > s200)
        mwhy = f"{M.canonical(a.benchmark)} {'above' if b[-1] > s50 else 'below'} 50-DMA, 50-DMA {'above' if s50 > s200 else 'below'} 200-DMA"
    except Exception:
        pass
    res, no_fund = [], []
    for s in syms:
        if s not in fund:
            no_fund.append(s)
            continue
        r = letters(fund[s], hold.get(s), data.get(s), ratings.get(s), market_ok, a)
        r["why"]["M"] = mwhy
        latest = fund[s][-1]
        res.append({"symbol": s, "tag": S.tag(meta, s), "latest_quarter": latest["period"].isoformat(), **r})
    res.sort(key=lambda x: (-x["score"], -(ratings.get(x["symbol"]) or 0)))
    stale = [x["symbol"] for x in res if (date.today() - date.fromisoformat(x["latest_quarter"])).days > 150]
    return {"universe": a.universe or Path(a.fundamentals).name, "evaluated": len(res), "market": {"ok": market_ok, "why": mwhy},
            "results": res[:a.top], "full_matches": [x["symbol"] for x in res if x["score"] >= a.min_score],
            "no_fundamentals": len(no_fund), "stale_results": stale,
            "notes": src.notes + ([f"no candles: {', '.join(missing[:10])}"] if missing else [])}


def to_markdown(d: dict) -> str:
    L = [f"## CAN SLIM ({d['universe']}): {len(d['full_matches'])} stocks score 6+ of 7",
         f"M (market): {'pass' if d['market']['ok'] else 'fail' if d['market']['ok'] is False else 'n/a'}, {d['market']['why']}.", "",
         "| Symbol | Score | C | A | N | S | L | I | M | Latest qtr | Notes |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    sym = lambda v: "✓" if v else ("✗" if v is False else "-")
    for x in d["results"]:
        lt = x["letters"]
        name = x["symbol"] + (f" ({x['tag']})" if x["tag"] else "")
        L.append(f"| {name} | {x['score']}/{x['known']} | " + " | ".join(sym(lt[k]) for k in "CANSLIM") +
                 f" | {x['latest_quarter']} | {x['why'].get('C', '')}; {x['why'].get('A', '')}; {x['why'].get('L', '')} |")
    if d["stale_results"]:
        L.append(f"\nResults older than ~5 months (update the file): {', '.join(d['stale_results'][:15])}")
    if d["no_fundamentals"]:
        L.append(f"{d['no_fundamentals']} universe stocks had no rows in the fundamentals file and were skipped.")
    if d["notes"]:
        L += ["", "Notes: " + " | ".join(d["notes"])]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--fundamentals", required=True)
    p.add_argument("--holdings")
    p.add_argument("--universe", help="default: symbols in the fundamentals file (RS is ranked within them)")
    p.add_argument("--symbols"); p.add_argument("--limit", type=int)
    p.add_argument("--benchmark", default="NIFTY 500")
    p.add_argument("--min-c", type=float, default=25); p.add_argument("--min-sales", type=float, default=20)
    p.add_argument("--min-a", type=float, default=25); p.add_argument("--min-rs", type=int, default=80)
    p.add_argument("--max-from-high", type=float, default=15)
    p.add_argument("--min-score", type=int, default=6)
    p.add_argument("--top", type=int, default=30)
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
