#!/usr/bin/env python3
"""Dividend yield, consistency and growth screen for NSE stocks from NSE corporate-action files.

  dividends.py --actions CF-CA-equities.csv
  dividends.py --actions ca.csv --universe nifty500 --min-yield 2 --min-years 5
  dividends.py --actions ca.csv --upcoming 30            # ex-dates in the next 30 days
  dividends.py --actions ca.csv --pullback               # dividend payers pulling back in an uptrend

actions CSV: NSE → Corporate filings → Corporate actions export (SYMBOL, PURPOSE, EX-DATE ...),
any years you want (5+ years for consistency and growth). PURPOSE text such as
"Interim Dividend - Rs 5 Per Share" or "Final Dividend - Re 0.50 Per Share" is parsed;
"Special Dividend" is reported but excluded from the trailing yield (--include-special).
Yields use the latest close from candles (--data-dir, cache or Dhan).
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import indicators as I, market as M, screen as S  # noqa: E402
from nse_core.participants import parse_any_date  # noqa: E402
from nse_core.timeutil import now_ist, parse_date  # noqa: E402

AMT = re.compile(r"(?:rs\.?|re\.?|inr|₹)\s*([0-9]+(?:\.[0-9]+)?)", re.I)


def parse_actions(path) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            sym = (r.get("symbol") or "").upper()
            purpose = r.get("purpose") or r.get("subject") or ""
            ex = r.get("ex-date") or r.get("ex date") or r.get("exdate")
            if not sym or "dividend" not in purpose.lower() or not ex or ex == "-":
                continue
            # one line can hold several: "Final Dividend - Rs 5 Per Share / Special Dividend - Rs 3 Per Share"
            for part in re.split(r"/|\band\b", purpose):
                if "dividend" not in part.lower():
                    continue
                m = AMT.search(part)
                if not m:
                    continue
                out.setdefault(sym, []).append({"ex_date": parse_any_date(ex), "amount": float(m.group(1)),
                                                "special": "special" in part.lower(), "text": part.strip()})
    for v in out.values():
        v.sort(key=lambda x: x["ex_date"])
    return out


def fy(d: date) -> int:
    return d.year if d.month >= 4 else d.year - 1


def run(a) -> dict:
    acts = parse_actions(a.actions)
    src = M.source_from_args(a, need_master=(a.universe == "fno"))
    today = parse_date(a.as_of) if a.as_of else now_ist().date()
    if a.universe or a.symbols:
        syms, meta = S.load_symbols(a, src)
        syms = [s for s in syms if s in acts]
    else:
        syms, meta = sorted(acts), {}
    upcoming = []
    for s in sorted(acts):
        for x in acts[s]:
            if a.upcoming and today <= x["ex_date"] <= today + timedelta(days=a.upcoming):
                upcoming.append({"symbol": s, "ex_date": x["ex_date"].isoformat(), "amount": x["amount"], "text": x["text"]})
    data, missing = S.load_candles(src, syms, days=400, quiet=a.json, min_rows=20)
    res = []
    for s in syms:
        divs = acts[s]
        ttm = [x for x in divs if today - timedelta(days=365) < x["ex_date"] <= today and (a.include_special or not x["special"])]
        by_fy = {}
        for x in divs:
            if not x["special"]:
                by_fy[fy(x["ex_date"])] = by_fy.get(fy(x["ex_date"]), 0) + x["amount"]
        cur_fy = fy(today)
        full = {k: v for k, v in by_fy.items() if k < cur_fy}
        years = len(full)
        ks = sorted(full)
        growth = None
        if len(ks) >= 4 and full[ks[-4]] > 0:
            growth = 100 * ((full[ks[-1]] / full[ks[-4]]) ** (1 / 3) - 1)
        cuts = sum(1 for p, q in zip(ks, ks[1:]) if full[q] < full[p] * 0.9)
        rec = {"symbol": s, "tag": S.tag(meta, s), "industry": meta.get(s, {}).get("industry", ""),
               "ttm_dps": round(sum(x["amount"] for x in ttm), 2), "years_paid": years, "dps_cagr_3y": round(growth, 1) if growth is not None else None,
               "cuts": cuts, "last_ex_date": divs[-1]["ex_date"].isoformat(), "specials_ttm": sum(1 for x in divs if x["special"] and today - timedelta(days=365) < x["ex_date"] <= today)}
        rows = data.get(s)
        if rows:
            c = M.closes(rows)
            rec["close"] = round(c[-1], 2)
            rec["yield_pct"] = round(100 * rec["ttm_dps"] / c[-1], 2) if c[-1] else None
            s50, s200 = I.sma(c, 50)[-1], I.sma(c, 200)[-1]
            rec["pullback"] = bool(s50 and s200 and s200 < c[-1] < s50 and c[-1] >= 0.9 * s50)
            rec["above_200dma"] = bool(s200 and c[-1] > s200)
        else:
            rec["yield_pct"] = None
        res.append(rec)
    keep = [r for r in res if (r["yield_pct"] or 0) >= a.min_yield and r["years_paid"] >= a.min_years
            and (a.max_cuts is None or r["cuts"] <= a.max_cuts)]
    if a.pullback:
        keep = [r for r in keep if r.get("pullback")]
    keep.sort(key=lambda r: -(r["yield_pct"] or 0))
    return {"as_of": today.isoformat(), "stocks_with_dividends": len(acts), "evaluated": len(res), "passed": keep[:a.top],
            "upcoming_ex_dates": sorted(upcoming, key=lambda x: x["ex_date"]),
            "filters": {"min_yield": a.min_yield, "min_years": a.min_years, "max_cuts": a.max_cuts, "pullback": a.pullback},
            "notes": src.notes + ([f"no candles: {', '.join(missing[:10])}"] if missing else [])}


def to_markdown(d: dict) -> str:
    f = d["filters"]
    L = [f"## Dividend screen {d['as_of']}: {len(d['passed'])} stocks with yield >= {f['min_yield']}% and {f['min_years']}+ years of dividends"
         + (" (pullback in an uptrend)" if f["pullback"] else ""), "",
         "| Symbol | Yield % | TTM DPS | Close | Years paid | 3y DPS CAGR % | Cuts | Last ex-date | Industry |", "|---|---|---|---|---|---|---|---|---|"]
    for r in d["passed"]:
        sym = r["symbol"] + (f" ({r['tag']})" if r["tag"] else "")
        L.append(f"| {sym} | {r['yield_pct']} | {r['ttm_dps']} | {r.get('close', '-')} | {r['years_paid']} | {r['dps_cagr_3y']} | "
                 f"{r['cuts']} | {r['last_ex_date']} | {r['industry']} |")
    if d["upcoming_ex_dates"]:
        L += ["", "Upcoming ex-dates:"] + [f"- {x['ex_date']} {x['symbol']}: {x['text']}" for x in d["upcoming_ex_dates"]]
    L.append("\nDividends are taxed at your slab rate, with 10% TDS once a company pays you more than Rs 10,000 in a year. "
             "Buying just before the ex-date for the dividend rarely pays: the price drops by about the dividend.")
    if d["notes"]:
        L += ["", "Notes: " + " | ".join(d["notes"])]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--actions", required=True)
    p.add_argument("--universe"); p.add_argument("--symbols"); p.add_argument("--limit", type=int)
    p.add_argument("--min-yield", type=float, default=0.0); p.add_argument("--min-years", type=int, default=0)
    p.add_argument("--max-cuts", type=int)
    p.add_argument("--pullback", action="store_true", help="above 200-DMA, below 50-DMA, within 10%% of it")
    p.add_argument("--include-special", action="store_true")
    p.add_argument("--upcoming", type=int, default=0, help="list ex-dates in the next N days")
    p.add_argument("--top", type=int, default=30)
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
