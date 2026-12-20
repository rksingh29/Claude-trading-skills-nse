#!/usr/bin/env python3
"""Follow-through day (FTD) and distribution-day tracker for Nifty indices.

  ftd.py                                     # Nifty 50, volume from NIFTYBEES
  ftd.py --index "NIFTY 500" --volume-proxy NONE
  ftd.py --data-dir candles/ --no-dhan --json

O'Neil's method, tuned for Nifty:
  correction  : close at least --min-correction % below the prior 52-week closing high
  rally day 1 : first up close after the correction low (an undercut of the low resets it)
  FTD         : on day --earliest-day (4) .. --latest-day (12) of the attempt, a close up
                at least --min-gain % (1.2) on volume above the prior session
  failure     : a close below the rally low after the FTD
Distribution day: close down at least 0.2% on higher volume than the prior day,
counted over the last 25 sessions (a 6%+ rally above it removes it).

Dhan's index candles carry no volume, so volume comes from an index ETF
(NIFTYBEES for Nifty 50, BANKBEES for Bank Nifty) or a CSV volume column.
Without volume the gain test alone is applied and the output says so.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import market as M  # noqa: E402

PROXY = {"NIFTY 50": "NIFTYBEES", "NIFTY BANK": "BANKBEES", "NIFTY 500": "NIFTYBEES",
         "NIFTY NEXT 50": "JUNIORBEES", "NIFTY IT": "ITBEES", "NIFTY PSU BANK": "PSUBNKBEES"}


def attach_volume(rows: list[dict], proxy_rows: list[dict] | None) -> tuple[list[dict], str]:
    if any((r.get("volume") or 0) > 0 for r in rows[-30:]):
        return rows, "index volume"
    if proxy_rows:
        vm = {r["date"]: float(r.get("volume") or 0) for r in proxy_rows}
        out = [{**r, "volume": vm.get(r["date"])} for r in rows]
        if sum(1 for r in out[-30:] if r["volume"]) >= 20:
            return out, "proxy volume"
    return [{**r, "volume": None} for r in rows], "none"


def detect(rows: list[dict], min_correction=5.0, min_gain=1.2, earliest=4, latest=12, lookback=252) -> dict:
    c = [float(r["close"]) for r in rows]
    lo = [float(r["low"]) for r in rows]
    v = [r.get("volume") for r in rows]
    has_vol = any(x for x in v[-30:])
    n = len(c)
    events = []
    state = "uptrend"
    peak_i = 0
    low_i = day1 = ftd_i = None
    for i in range(1, n):
        start = max(0, i - lookback)
        if state in ("uptrend", "ftd") and c[i] >= max(c[start:i + 1]):
            peak_i = i
            if state == "ftd":
                events.append({"date": rows[i]["date"], "event": "new closing high after FTD"})
                state = "uptrend"
        dd = (c[i] / c[peak_i] - 1) * 100
        if state == "uptrend":
            if dd <= -min_correction:
                state, low_i, day1 = "correction", i, None
                events.append({"date": rows[i]["date"], "event": f"correction: {dd:.1f}% from {rows[peak_i]['date']} high"})
            continue
        if state in ("correction", "rally"):
            if lo[i] < lo[low_i]:
                if state == "rally":
                    events.append({"date": rows[i]["date"], "event": "rally attempt failed: undercut the low"})
                state, low_i, day1 = "correction", i, None
                continue
            if state == "correction" and c[i] > c[i - 1]:
                state, day1 = "rally", i
                events.append({"date": rows[i]["date"], "event": f"rally attempt day 1 (low {lo[low_i]:,.2f} on {rows[low_i]['date']})"})
                continue
            if state == "rally":
                day = i - day1 + 1
                gain = (c[i] / c[i - 1] - 1) * 100
                vol_ok = (not has_vol) or (v[i] and v[i - 1] and v[i] > v[i - 1])
                if earliest <= day <= latest and gain >= min_gain and vol_ok:
                    state, ftd_i = "ftd", i
                    events.append({"date": rows[i]["date"], "event": f"FOLLOW-THROUGH DAY: day {day}, +{gain:.2f}%"
                                   + ("" if has_vol else " (volume not checked)")})
                elif day > latest:
                    events.append({"date": rows[i]["date"], "event": f"no FTD by day {latest}; attempt stale"})
                    state, day1 = "correction", None
            continue
        if state == "ftd":
            if c[i] < lo[low_i]:
                events.append({"date": rows[i]["date"], "event": "FTD FAILED: closed below the rally low"})
                state, low_i, day1, ftd_i = "correction", i, None, None
    # current status
    rally_day = (n - day1) if state == "rally" and day1 is not None else None
    status = {"uptrend": "Confirmed uptrend (no active correction)",
              "correction": "Correction: waiting for a rally attempt",
              "rally": f"Rally attempt, day {rally_day}: FTD window is days {earliest}-{latest}",
              "ftd": f"Follow-through confirmed on {rows[ftd_i]['date']}" if ftd_i is not None else "FTD"}[state]
    # distribution days (last 25 sessions)
    dist = []
    for i in range(max(1, n - 25), n):
        chg = (c[i] / c[i - 1] - 1) * 100
        if chg <= -0.2 and (not has_vol or (v[i] and v[i - 1] and v[i] > v[i - 1])):
            if max(c[i:]) < c[i] * 1.06:
                dist.append({"date": rows[i]["date"], "chg_pct": round(chg, 2)})
    return {"state": state, "status": status, "rally_day": rally_day,
            "rally_low": round(lo[low_i], 2) if low_i is not None and state != "uptrend" else None,
            "ftd_date": rows[ftd_i]["date"] if ftd_i is not None else None,
            "pct_from_high": round((c[-1] / c[peak_i] - 1) * 100, 2), "peak_date": rows[peak_i]["date"],
            "distribution_days_25": len(dist), "distribution_days": dist, "volume_checked": has_vol,
            "events": events[-8:]}


def regime(d: dict) -> dict:
    base = {"uptrend": 75, "ftd": 65, "rally": 35, "correction": 20}[d["state"]]
    dd = d["distribution_days_25"]
    pen = 0 if dd <= 3 else 10 if dd <= 5 else 20
    sc = max(0, base - pen)
    lab = d["status"] + (f"; {dd} distribution days in 25 sessions" if dd else "")
    return {"score": sc, "label": lab, "state": d["state"],
            "distribution_warning": dd >= 5}


def run(a) -> dict:
    src = M.source_from_args(a, need_master=a.volume_proxy not in ("NONE", ""))
    idx = M.canonical(a.index)
    rows = src.daily(idx, days=400)
    proxy = a.volume_proxy or PROXY.get(idx)
    prow, note = None, ""
    if proxy and proxy != "NONE":
        try:
            prow = src.daily(proxy, days=400)
        except Exception as e:
            note = f"volume proxy {proxy} unavailable ({e.__class__.__name__})"
    rows, vsrc = attach_volume(rows, prow)
    d = detect(rows, a.min_correction, a.min_gain, a.earliest_day, a.latest_day)
    d.update({"index": idx, "as_of": rows[-1]["date"], "close": float(rows[-1]["close"]),
              "volume_source": vsrc if vsrc != "proxy volume" else f"{proxy} volume",
              "regime": regime(d), "notes": src.notes + ([note] if note else [])})
    return d


def to_markdown(d: dict) -> str:
    L = [f"## {d['index']} {d['as_of']}: **{d['status']}**", "",
         f"- Close {d['close']:,.2f}, {d['pct_from_high']}% from the {d['peak_date']} closing high",
         f"- Distribution days in the last 25 sessions: {d['distribution_days_25']}"
         + (f" ({', '.join(x['date'] for x in d['distribution_days'])})" if d["distribution_days"] else ""),
         f"- Volume source: {d['volume_source']}" + ("" if d["volume_checked"] else " (FTD and distribution tests are price-only)")]
    if d["rally_low"]:
        L.append(f"- Rally low to hold: {d['rally_low']:,.2f}")
    L += ["", "Recent events:"] + [f"- {e['date']}: {e['event']}" for e in d["events"]]
    if d["notes"]:
        L += ["", "Notes: " + " | ".join(d["notes"])]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--index", default="NIFTY 50")
    p.add_argument("--volume-proxy", help="ETF symbol for volume, or NONE (default by index)")
    p.add_argument("--min-correction", type=float, default=5.0)
    p.add_argument("--min-gain", type=float, default=1.2)
    p.add_argument("--earliest-day", type=int, default=4)
    p.add_argument("--latest-day", type=int, default=12)
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
