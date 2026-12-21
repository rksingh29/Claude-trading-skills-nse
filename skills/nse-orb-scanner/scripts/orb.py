#!/usr/bin/env python3
"""Opening-range breakout (ORB) scanner and entry timer for NSE futures and F&O stocks.

  orb.py --symbols NIFTY,BANKNIFTY                       # front-month index futures, today, live from Dhan
  orb.py --symbols RELIANCE,TCS,SBIN --or-minutes 30     # stocks in the cash market (or --stock-futures)
  orb.py --csv-dir bars/ --symbols NIFTY --date 2026-12-18   # bars/NIFTY.csv: datetime,open,high,low,close,volume
  orb.py --symbols NIFTY --write-plan NIFTY              # save the NIFTY setup as plan.json

Rules (all flags):
  opening range  first --or-minutes (15) after 09:15
  trigger        first --interval-minute bar (5) closing beyond the range, at or before --cutoff (11:30)
  confirmation   breakout bar volume >= --volx (1.5) x the average opening-range bar; close on the right side of VWAP
                 --confirm retest waits for a pullback that touches the range edge and closes back outside it
  filters        range width vs ATR from the last 10 sessions: skip if wider than --max-or-atr (0.6);
                 flag if narrower than 0.25 ATR (often a trend day)
  plan           entry = trigger close (or range edge + 0.05% while armed); stop = other side of the range
                 (--stop mid uses the middle); target = --target-r (2) x risk; square-off 15:15
States: FORMING, ARMED (range set, no trigger yet), TRIGGERED, EXPIRED (no trigger by cut-off), SKIP.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import intraday as D, market as M, plan as PL  # noqa: E402
from nse_core.timeutil import now_ist, parse_date, parse_hhmm  # noqa: E402


def daily_atr(sessions: dict[str, list[dict]], before: str, n: int = 10) -> float | None:
    days = [d for d in sorted(sessions) if d < before][-(n + 1):]
    if len(days) < 3:
        return None
    trs, prev_c = [], None
    for d in days:
        b = sessions[d]
        h = max(float(x["high"]) for x in b); l = min(float(x["low"]) for x in b); c = float(b[-1]["close"])
        trs.append(max(h - l, abs(h - prev_c), abs(l - prev_c)) if prev_c is not None else h - l)
        prev_c = c
    return sum(trs[-n:]) / len(trs[-n:])


def scan_session(bars: list[dict], a, atr: float | None, prev_close: float | None, now_t: time | None) -> dict:
    orr = D.opening_range(bars, a.or_minutes)
    if not orr:
        return {"state": "FORMING", "reason": "no bars yet"}
    hi, lo = orr["high"], orr["low"]
    width = hi - lo
    out = {"or_high": round(hi, 2), "or_low": round(lo, 2), "or_width": round(width, 2),
           "or_width_pct": round(100 * width / lo, 3), "or_minutes": a.or_minutes}
    if prev_close:
        out["gap_pct"] = round(100 * (float(bars[0]["open"]) / prev_close - 1), 2)
    if atr:
        out["or_atr_ratio"] = round(width / atr, 2)
    if not orr["complete"] and (now_t is None or D.minutes_from_open(bars[-1]["_dt"]) < a.or_minutes):
        out.update(state="FORMING", reason=f"range still forming until {a.or_minutes} minutes after 09:15")
        return out
    flags = []
    if atr and width > a.max_or_atr * atr:
        out.update(state="SKIP", reason=f"range is {width / atr:.2f} ATR wide (> {a.max_or_atr}): stop too far, chop likely")
        return out
    if atr and width < 0.25 * atr:
        flags.append("narrow range (< 0.25 ATR): trend day more likely")
    avg_or_vol = orr["volume"] / max(1, orr["bars"])
    cutoff = parse_hhmm(a.cutoff)
    after = [b for b in bars if D.minutes_from_open(b["_dt"]) >= a.or_minutes]
    trig = None
    pending = None
    for i, b in enumerate(after):
        t = b["_dt"].time()
        c = float(b["close"])
        vw = D.vwap([x for x in bars if x["_dt"] <= b["_dt"]])
        side = "long" if c > hi else "short" if c < lo else None
        if pending:
            p_side, _ = pending
            edge = hi if p_side == "long" else lo
            touched = float(b["low"]) <= edge if p_side == "long" else float(b["high"]) >= edge
            back_out = c > edge if p_side == "long" else c < edge
            if t > cutoff:
                break
            if touched and back_out:
                trig = (p_side, b, "retest")
                break
            if (p_side == "long" and c < lo) or (p_side == "short" and c > hi):
                pending = None  # failed breakout
            continue
        if not side:
            continue
        if t > cutoff:
            break
        vol_ok = avg_or_vol == 0 or float(b.get("volume") or 0) >= a.volx * avg_or_vol
        vwap_ok = vw is None or (c > vw if side == "long" else c < vw)
        if not (vol_ok and vwap_ok):
            flags.append(f"{b['_dt'].strftime('%H:%M')} {side} break ignored: "
                         + ("low volume" if not vol_ok else "wrong side of VWAP"))
            continue
        if a.confirm == "retest":
            pending = (side, b)
            continue
        trig = (side, b, "close")
        break
    last = bars[-1]
    lc = float(last["close"])
    out["last"] = round(lc, 2); out["last_time"] = last["_dt"].strftime("%H:%M")
    out["flags"] = flags
    if trig:
        side, b, how = trig
        entry = float(b["close"])
        stop = (hi + lo) / 2 if a.stop == "mid" else (lo if side == "long" else hi)
        risk = abs(entry - stop)
        target = entry + a.target_r * risk if side == "long" else entry - a.target_r * risk
        out.update(state="TRIGGERED", side=side, trigger_time=b["_dt"].strftime("%H:%M"), trigger_how=how,
                   entry=round(entry, 2), stop=round(stop, 2), target=round(target, 2), risk_pts=round(risk, 2))
        sgn = 1 if side == "long" else -1
        post = [x for x in bars if x["_dt"] > b["_dt"]]
        result = "open"
        for x in post:
            if (float(x["low"]) <= stop) if side == "long" else (float(x["high"]) >= stop):
                result = f"stopped {x['_dt'].strftime('%H:%M')}"; break
            if (float(x["high"]) >= target) if side == "long" else (float(x["low"]) <= target):
                result = f"target hit {x['_dt'].strftime('%H:%M')}"; break
        out["result_so_far"] = result
        out["r_now"] = round(sgn * (lc - entry) / risk, 2) if risk else None
        return out
    now_cut = (now_t or last["_dt"].time()) > cutoff
    if now_cut:
        out.update(state="EXPIRED", reason=f"no confirmed breakout by {a.cutoff}")
    else:
        buf = a.buffer_pct / 100
        out.update(state="ARMED", reason="range set; waiting for a confirmed close outside it",
                   long_trigger=round(hi * (1 + buf), 2), short_trigger=round(lo * (1 - buf), 2),
                   long_stop=round((hi + lo) / 2 if a.stop == "mid" else lo, 2),
                   short_stop=round((hi + lo) / 2 if a.stop == "mid" else hi, 2))
        if pending:
            out["reason"] = f"{pending[0]} breakout at {pending[1]['_dt'].strftime('%H:%M')}; waiting for a retest of the range edge"
    return out


def load_bars(a, sym: str, src_master, day: date) -> tuple[list[dict], dict]:
    if a.csv_dir:
        p = M.find_csv(a.csv_dir, sym)
        if not p:
            raise FileNotFoundError(f"no {sym}.csv in {a.csv_dir}")
        from nse_core import contracts
        try:
            lot, kind = contracts.spec(sym).lot_size, "future"
        except KeyError:
            lot, kind = (None, "future") if a.stock_futures else (1, "equity_intraday")
        return D.read_intraday_csv(p), {"symbol": sym.upper(), "kind": kind, "lot_size": lot,
                                        "underlying": sym.upper(), "security_id": None}
    from nse_core.dhan_client import DhanClient
    inst = D.resolve_intraday(sym, src_master, day, a.stock_futures)
    rows = D.fetch_bars(DhanClient(), inst, day - timedelta(days=21), day, a.interval)
    return rows, inst


def run(a) -> dict:
    day = parse_date(a.date) if a.date else now_ist().date()
    now_t = None if a.date else now_ist().time()
    master = None
    notes = []
    if not a.csv_dir:
        try:
            master, note = M.ensure_master(a.scrip_master)
            if note:
                notes.append(note)
        except FileNotFoundError as e:
            raise SystemExit(f"ERROR: {e}")
    res = []
    for sym in [s.strip().upper() for s in a.symbols.split(",") if s.strip()]:
        try:
            rows, inst = load_bars(a, sym, master, day)
        except Exception as e:
            res.append({"symbol": sym, "state": "ERROR", "reason": str(e)}); continue
        sessions = D.bars_by_session(rows)
        today = sessions.get(day.isoformat())
        if not today:
            res.append({"symbol": sym, "state": "NO DATA", "reason": f"no bars for {day}"}); continue
        if a.interval > 1 and len(today) > 1 and (today[1]["_dt"] - today[0]["_dt"]).seconds < a.interval * 60:
            today = D.resample(today, a.interval)
        prev_days = [d for d in sorted(sessions) if d < day.isoformat()]
        prev_close = float(sessions[prev_days[-1]][-1]["close"]) if prev_days else None
        r = scan_session(today, a, daily_atr(sessions, day.isoformat()), prev_close, now_t)
        res.append({"symbol": sym, "contract": inst.get("symbol"), "kind": inst["kind"], "lot_size": inst.get("lot_size"),
                    "security_id": inst.get("security_id"), "segment": inst.get("segment"), **r})
    order = {"TRIGGERED": 0, "ARMED": 1, "FORMING": 2, "EXPIRED": 3, "SKIP": 4, "NO DATA": 5, "ERROR": 6}
    res.sort(key=lambda x: order.get(x["state"], 9))
    out = {"date": day.isoformat(), "or_minutes": a.or_minutes, "interval": a.interval, "cutoff": a.cutoff,
           "confirm": a.confirm, "results": res, "notes": notes}
    if a.write_plan:
        out["plan_written"] = write_plan(a, res, day)
    return out


def write_plan(a, res, day) -> str:
    r = next((x for x in res if x["symbol"] == a.write_plan.upper()), None)
    if not r or r["state"] not in ("TRIGGERED", "ARMED"):
        raise SystemExit(f"ERROR: {a.write_plan} has no ARMED or TRIGGERED setup to save")
    if r["state"] == "TRIGGERED":
        side, entry, stop, target, status = r["side"], r["entry"], r["stop"], r["target"], "triggered"
    else:
        side = a.side or "long"
        entry = r[f"{side}_trigger"]; stop = r[f"{side}_stop"]
        risk = abs(entry - stop)
        target = round(entry + a.target_r * risk if side == "long" else entry - a.target_r * risk, 2)
        status = "armed"
    p = PL.new(r["symbol"], "future" if r["kind"] == "future" else "equity_intraday", side, entry, stop, target,
               created_by="nse-orb-scanner", setup=f"orb-{a.or_minutes}", contract=r.get("contract"),
               security_id=r.get("security_id"), lot_size=r.get("lot_size"), status=status,
               segment=r.get("segment"),
               opening_range={"high": r["or_high"], "low": r["or_low"], "minutes": a.or_minutes},
               entry_time=r.get("trigger_time"), cutoff=a.cutoff, target_r=a.target_r)
    p["date"] = day.isoformat()
    return str(PL.save(p, a.plan_path))


def to_markdown(d: dict) -> str:
    L = [f"## ORB scan {d['date']} ({d['or_minutes']}-minute range, {d['interval']}-minute bars, entries until {d['cutoff']}, confirm {d['confirm']})", "",
         "| Symbol | State | Range | Width % | Width/ATR | Gap % | Signal | Entry | Stop | Target | Now |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in d["results"]:
        rng = f"{r['or_low']:,.2f}-{r['or_high']:,.2f}" if "or_high" in r else "-"
        if r["state"] == "TRIGGERED":
            sig = f"{r['side']} {r['trigger_time']} ({r['trigger_how']}); {r['result_so_far']}"
            e, s, t = r["entry"], r["stop"], r["target"]
        elif r["state"] == "ARMED":
            sig = f"buy > {r['long_trigger']:,.2f} / sell < {r['short_trigger']:,.2f}"
            e = s = t = "-"
        else:
            sig, e, s, t = r.get("reason", ""), "-", "-", "-"
        now = f"{r['last']:,.2f} @ {r['last_time']}" + (f" ({r['r_now']:+}R)" if r.get("r_now") is not None else "") if "last" in r else "-"
        L.append(f"| {r['symbol']} | **{r['state']}** | {rng} | {r.get('or_width_pct', '-')} | {r.get('or_atr_ratio', '-')} | "
                 f"{r.get('gap_pct', '-')} | {sig} | {e} | {s} | {t} | {now} |")
    flags = [f"{r['symbol']}: {f}" for r in d["results"] for f in r.get("flags", [])]
    if flags:
        L += ["", "Notes:"] + [f"- {f}" for f in flags[:12]]
    if d.get("plan_written"):
        L.append(f"\nPlan saved to {d['plan_written']}. Next: nse-intraday-time-machine, then `size.py plan`.")
    L.append("\nSquare-off by 15:15. ORB on expiry days and RBI/CPI mornings is noisier; skip or halve size.")
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--symbols", required=True)
    p.add_argument("--date"); p.add_argument("--csv-dir"); p.add_argument("--scrip-master")
    p.add_argument("--stock-futures", action="store_true", help="scan stock futures instead of the cash market")
    p.add_argument("--or-minutes", type=int, default=15)
    p.add_argument("--interval", type=int, default=5, choices=[1, 5, 15])
    p.add_argument("--cutoff", default="11:30")
    p.add_argument("--confirm", choices=["close", "retest"], default="close")
    p.add_argument("--volx", type=float, default=1.5)
    p.add_argument("--max-or-atr", type=float, default=0.6)
    p.add_argument("--stop", choices=["range", "mid"], default="range")
    p.add_argument("--target-r", type=float, default=2.0)
    p.add_argument("--buffer-pct", type=float, default=0.05)
    p.add_argument("--write-plan", metavar="SYMBOL"); p.add_argument("--plan-path")
    p.add_argument("--side", choices=["long", "short"], help="for an ARMED plan: which side to save")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
