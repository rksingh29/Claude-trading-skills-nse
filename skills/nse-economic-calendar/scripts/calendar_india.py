#!/usr/bin/env python3
"""Upcoming India market events: RBI policy, data releases, Budget, F&O expiries, holidays, plus your own events.

  calendar_india.py                         # next 14 days
  calendar_india.py --days 45 --from 2027-01-01
  calendar_india.py --events my_events.csv  # add FOMC, results, elections ... (date,event[,time,impact])
  calendar_india.py --json

Built-in:
  - RBI MPC decisions FY 2026-27 (announced on the last day of each meeting, ~10:00 IST)
  - Union Budget, 1 February
  - Recurring releases on their usual dates (approximate; verify on mospi.gov.in / rbi.org.in):
    CPI ~12th 16:00, WPI ~14th 12:00, IIP ~28th 16:00, GDP last working day of Feb/May/Aug/Nov 16:00,
    GST collections 1st, HSBC manufacturing PMI 1st working day, services PMI 3rd working day,
    trade balance ~15th
  - Index F&O expiries (contracts module) and NSE holidays from ~/.nse-trading/holidays.txt
Flags events that land on an expiry day or within a day of one.
"""
from __future__ import annotations

import argparse
import calendar
import csv
import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import contracts  # noqa: E402
from nse_core.participants import parse_any_date  # noqa: E402
from nse_core.timeutil import now_ist  # noqa: E402

AS_OF = "2026-12"
# RBI press release (FY27 MPC schedule): meetings Apr 6-8, Jun 3-5, Aug 3-5, Oct 5-7, Dec 2-4 2026, Feb 3-5 2027.
RBI_DECISIONS = [date(2026, 4, 8), date(2026, 6, 5), date(2026, 8, 5), date(2026, 10, 7), date(2026, 12, 4), date(2027, 2, 5)]


def working_day(d: date, hol, forward=True) -> date:
    while d.weekday() >= 5 or d in hol:
        d += timedelta(days=1 if forward else -1)
    return d


def nth_working_day(y, m, n, hol) -> date:
    d = date(y, m, 1)
    k = 0
    while True:
        if d.weekday() < 5 and d not in hol:
            k += 1
            if k == n:
                return d
        d += timedelta(days=1)


def builtin(start: date, end: date, hol) -> list[dict]:
    ev = []
    for d in RBI_DECISIONS:
        ev.append({"date": d, "time": "10:00", "event": "RBI MPC policy decision (repo rate, stance)", "impact": "high", "src": "RBI"})
    y, m = start.year, start.month
    while date(y, m, 1) <= end:
        last = date(y, m, calendar.monthrange(y, m)[1])
        rec = [
            (working_day(date(y, m, 12), hol), "16:00", "CPI inflation (prior month)", "high"),
            (working_day(date(y, m, 14), hol), "12:00", "WPI inflation (prior month)", "low"),
            (working_day(date(y, m, min(28, last.day)), hol), "16:00", "IIP industrial production", "low"),
            (date(y, m, 1), "", "GST collections (prior month)", "low"),
            (nth_working_day(y, m, 1, hol), "10:30", "HSBC India manufacturing PMI", "medium"),
            (nth_working_day(y, m, 3, hol), "10:30", "HSBC India services PMI", "low"),
            (working_day(date(y, m, 15), hol), "", "Merchandise trade balance", "low"),
        ]
        if m in (2, 5, 8, 11):
            rec.append((working_day(last, hol, forward=False), "16:00", "GDP (quarterly)", "high"))
        if m == 2:
            rec.append((date(y, 2, 1), "11:00", "Union Budget", "high"))
        for d, t, e, imp in rec:
            ev.append({"date": d, "time": t, "event": e, "impact": imp, "src": "recurring (approx.)"})
        m += 1
        if m == 13:
            y, m = y + 1, 1
    for sym, label in (("NIFTY", "Nifty weekly expiry"), ("BANKNIFTY", "Bank Nifty / FinNifty / Midcap Nifty monthly expiry"),
                       ("SENSEX", "Sensex weekly expiry (BSE)")):
        for e in contracts.upcoming_expiries(sym, start, 12, hol):
            if e <= end:
                ev.append({"date": e, "time": "15:30", "event": label, "impact": "expiry", "src": "contracts"})
    for h in hol:
        if start <= h <= end:
            ev.append({"date": h, "time": "", "event": "NSE trading holiday", "impact": "holiday", "src": "holidays.txt"})
    return ev


def user_events(path) -> list[dict]:
    out = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            if r.get("date") and r.get("event"):
                out.append({"date": parse_any_date(r["date"]), "time": r.get("time", ""), "event": r["event"],
                            "impact": r.get("impact", "medium"), "src": Path(path).name})
    return out


def run(a) -> dict:
    start = date.fromisoformat(a.from_date) if a.from_date else now_ist().date()
    end = start + timedelta(days=a.days)
    hol = contracts.load_holidays()
    ev = builtin(start, end, hol) + (user_events(a.events) if a.events else [])
    ev = [e for e in ev if start <= e["date"] <= end]
    exp_days = {e["date"] for e in ev if e["impact"] == "expiry"}
    for e in ev:
        if e["impact"] not in ("expiry", "holiday"):
            near = [x for x in exp_days if abs((x - e["date"]).days) <= 1]
            if near:
                e["near_expiry"] = True
    order = {"high": 0, "medium": 1, "expiry": 2, "low": 3, "holiday": 4}
    ev.sort(key=lambda e: (e["date"], e.get("time") or "99", order.get(e["impact"], 5)))
    if a.min_impact == "high":
        ev = [e for e in ev if e["impact"] in ("high", "expiry", "holiday")]
    elif a.min_impact == "medium":
        ev = [e for e in ev if e["impact"] != "low"]
    return {"from": start.isoformat(), "to": end.isoformat(), "events": [{**e, "date": e["date"].isoformat()} for e in ev],
            "holidays_loaded": bool(hol), "as_of": AS_OF,
            "warnings": [] if hol else ["no holidays file (~/.nse-trading/holidays.txt): expiry and release dates are not holiday-adjusted"]}


def to_markdown(d: dict) -> str:
    high = [e for e in d["events"] if e["impact"] == "high"]
    L = [f"## India market calendar {d['from']} to {d['to']}: {len(high)} high-impact event(s)", "",
         "| Date | Time IST | Event | Impact | Note |", "|---|---|---|---|---|"]
    for e in d["events"]:
        dd = date.fromisoformat(e["date"]).strftime("%a %d %b")
        note = "near an expiry" if e.get("near_expiry") else ""
        L.append(f"| {dd} | {e['time']} | {e['event']} | {e['impact']} | {note} |")
    L += ["", "Recurring dates are approximate; check MoSPI and RBI release calendars. US events (FOMC, US CPI) "
          "are not built in: add them with --events."] + [f"Note: {w}" for w in d["warnings"]]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--from", dest="from_date"); p.add_argument("--days", type=int, default=14)
    p.add_argument("--events", help="CSV: date,event[,time,impact]")
    p.add_argument("--min-impact", choices=["low", "medium", "high"], default="low")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
