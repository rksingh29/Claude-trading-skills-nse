#!/usr/bin/env python3
"""Results-day reactions and post-results drift (PEAD) on NSE stocks.

  earnings.py --events results_dates.csv                 # recent events + history stats
  earnings.py --events results_dates.csv --days 10 --min-gap 4
  earnings.py --events results_dates.csv --data-dir candles/ --no-dhan --json

events CSV: symbol, date[, time]  (time: "pre", "during", "post" market, or HH:MM IST).
Get it from NSE → Corporate filings → Financial results (or Board meetings with
purpose "Financial Results"), or the user's broker results calendar.
Results announced after 15:30 IST react the next session; before 15:30 the same day.

For each event: gap %, reaction-day return, volume vs the 50-day average,
close location in the day's range, and drift after 5, 10 and 20 sessions.
PEAD candidates: events in the last --days sessions with a reaction of at
least --min-gap % (up or down), volume >= --min-volx x average, a close in
the outer half of the range, and the reaction-day low (or high, for shorts)
not yet broken.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import market as M, screen as S  # noqa: E402
from nse_core.participants import parse_any_date  # noqa: E402
from nse_core.timeutil import parse_hhmm  # noqa: E402


def load_events(path) -> list[dict]:
    out = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            sym = (r.get("symbol") or "").upper()
            d = r.get("date") or r.get("result date") or r.get("broadcast date/time") or r.get("meeting date")
            if not sym or not d:
                continue
            tm = (r.get("time") or "").lower()
            if not tm and " " in d and ":" in d:  # "18-Dec-2026 16:45:10"
                d, tm = d.split(" ", 1)
            after = False
            if tm in ("post", "after", "amc", "post-market"):
                after = True
            elif ":" in tm:
                after = parse_hhmm(tm) >= parse_hhmm("15:30")
            out.append({"symbol": sym, "date": parse_any_date(d).isoformat(), "after_close": after})
    return out


def reaction(rows: list[dict], ev: dict) -> dict | None:
    dates = [r["date"] for r in rows]
    i = next((k for k, d in enumerate(dates) if (d > ev["date"] if ev["after_close"] else d >= ev["date"])), None)
    if i is None or i < 51:
        return None
    t, y = rows[i], rows[i - 1]
    o, h, l, c = (float(t[k]) for k in ("open", "high", "low", "close"))
    yc = float(y["close"])
    v50 = S.avg([float(r.get("volume") or 0) for r in rows[i - 50:i]])
    ret = 100 * (c / yc - 1)
    rng = h - l
    out = {"symbol": ev["symbol"], "announced": ev["date"], "reaction_date": t["date"],
           "gap_pct": round(100 * (o / yc - 1), 2), "day_pct": round(ret, 2),
           "volume_x50": round(float(t.get("volume") or 0) / v50, 2) if v50 else None,
           "close_location": round((c - l) / rng, 2) if rng else 0.5,
           "reaction_high": round(h, 2), "reaction_low": round(l, 2), "sessions_since": len(rows) - 1 - i}
    for n in (5, 10, 20):
        out[f"drift_{n}d"] = round(100 * (float(rows[i + n]["close"]) / c - 1), 2) if i + n < len(rows) else None
    after = rows[i + 1:]
    out["drift_to_date"] = round(100 * (float(rows[-1]["close"]) / c - 1), 2)
    out["low_broken"] = any(float(r["low"]) < l for r in after)
    out["high_broken"] = any(float(r["high"]) > h for r in after)
    return out


def bucket(x):
    return "big up (>= +5%)" if x >= 5 else "up (+2 to +5%)" if x >= 2 else "flat (-2 to +2%)" if x > -2 else \
        "down (-5 to -2%)" if x > -5 else "big down (<= -5%)"


def run(a) -> dict:
    events = load_events(a.events)
    if not events:
        raise SystemExit("ERROR: no events read; need symbol and date columns")
    src = M.source_from_args(a)
    syms = sorted({e["symbol"] for e in events})
    if a.symbols:
        keep = {s.strip().upper() for s in a.symbols.split(",")}
        syms = [s for s in syms if s in keep]
    data, missing = S.load_candles(src, syms, days=a.history_days, quiet=a.json, min_rows=60)
    rx = []
    for e in events:
        if e["symbol"] in data:
            r = reaction(data[e["symbol"]], e)
            if r:
                rx.append(r)
    cands = []
    for r in rx:
        if r["sessions_since"] > a.days or abs(r["day_pct"]) < a.min_gap or (r["volume_x50"] or 0) < a.min_volx:
            continue
        if r["day_pct"] > 0 and r["close_location"] >= 0.5 and not r["low_broken"]:
            cands.append({**r, "side": "long", "stop_ref": r["reaction_low"]})
        elif r["day_pct"] < 0 and r["close_location"] <= 0.5 and not r["high_broken"]:
            cands.append({**r, "side": "short", "stop_ref": r["reaction_high"]})
    cands.sort(key=lambda x: -abs(x["day_pct"]) * (x["volume_x50"] or 1))
    stats = {}
    for r in rx:
        if r["drift_20d"] is None:
            continue
        b = stats.setdefault(bucket(r["day_pct"]), [])
        b.append(r["drift_20d"])
    stats_out = [{"bucket": k, "events": len(v), "avg_drift_20d": round(sum(v) / len(v), 2),
                  "pct_positive": round(100 * sum(1 for x in v if x > 0) / len(v))} for k, v in stats.items()]
    order = ["big up (>= +5%)", "up (+2 to +5%)", "flat (-2 to +2%)", "down (-5 to -2%)", "big down (<= -5%)"]
    stats_out.sort(key=lambda z: order.index(z["bucket"]))
    recent = sorted([r for r in rx if r["sessions_since"] <= a.days], key=lambda r: -abs(r["day_pct"]))
    return {"events": len(events), "measured": len(rx), "candidates": cands, "recent": recent[:a.top],
            "drift_stats": stats_out,
            "notes": src.notes + ([f"no candles: {', '.join(missing[:10])}"] if missing else [])}


def to_markdown(d: dict) -> str:
    L = [f"## Results reactions: {len(d['candidates'])} PEAD candidates ({d['measured']} of {d['events']} events measured)", ""]
    if d["candidates"]:
        L += ["| Symbol | Side | Reaction day | Gap % | Day % | Vol x50d | Close loc | Drift since % | Stop ref |",
              "|---|---|---|---|---|---|---|---|---|"]
        for x in d["candidates"]:
            L.append(f"| {x['symbol']} | {x['side']} | {x['reaction_date']} | {x['gap_pct']} | {x['day_pct']} | {x['volume_x50']} | "
                     f"{x['close_location']} | {x['drift_to_date']} | {x['stop_ref']:,.2f} |")
    if d["recent"]:
        L += ["", "Biggest recent reactions:", "", "| Symbol | Reaction day | Day % | Vol x50d | Drift since % | Low broken |", "|---|---|---|---|---|---|"]
        for x in d["recent"]:
            L.append(f"| {x['symbol']} | {x['reaction_date']} | {x['day_pct']} | {x['volume_x50']} | {x['drift_to_date']} | {'yes' if x['low_broken'] else 'no'} |")
    if d["drift_stats"]:
        L += ["", "20-session drift after the reaction, all measured events:", "", "| Reaction | Events | Avg drift % | % positive |", "|---|---|---|---|"]
        L += [f"| {z['bucket']} | {z['events']} | {z['avg_drift_20d']} | {z['pct_positive']}% |" for z in d["drift_stats"]]
    L.append("\nThe stop reference is the reaction day's low (long) or high (short). A close back through it ends the drift thesis.")
    if d["notes"]:
        L += ["", "Notes: " + " | ".join(d["notes"])]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--events", required=True)
    p.add_argument("--symbols")
    p.add_argument("--days", type=int, default=10, help="candidates: reactions within this many sessions")
    p.add_argument("--min-gap", type=float, default=4.0, help="min reaction-day move %%")
    p.add_argument("--min-volx", type=float, default=2.0)
    p.add_argument("--history-days", type=int, default=800, help="calendar days of candles for drift stats")
    p.add_argument("--top", type=int, default=15)
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
