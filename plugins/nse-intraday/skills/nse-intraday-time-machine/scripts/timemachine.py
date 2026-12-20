#!/usr/bin/env python3
"""Intraday time machine: replay the rest of today thousands of times for one NSE trade plan.

  timemachine.py                                     # the latest plan.json, now, live bars from Dhan
  timemachine.py --plan ~/.nse-trading/plans/X.json --replays 20000 --write
  timemachine.py --symbol NIFTY --instrument future --side long --entry 26080 --stop 26010 --target 26220 \
                 --csv-dir bars/ --date 2026-12-18 --now 10:05
  timemachine.py --plan opt.json --iv 13                # option plan, levels on the option premium or underlying

How it works
  pool    every full 5-minute session (09:15-15:30) of the last --sessions (60) days before the plan date;
          each bar becomes open/high/low/close ratios to the previous bar's close, filed by time of day
  replay  from --now to the square-off (15:15), each bar is drawn from a past session at the same time
          of day (+/- --window bars) and scaled to the current price. A not-yet-triggered plan fills when
          price trades through the entry (at the bar open if it gaps through) and only before the plan's
          cut-off. In a bar that touches both stop and target, the stop counts.
  options the underlying path is simulated and the option is repriced with Black-Scholes at the plan IV,
          with time decay to each bar. Levels are on the premium unless the plan has underlying_levels.
  history if the plan is an ORB plan, the same rule is re-run on each past session.
Outcomes: target first, stop first, square-off at 15:15 (open at the end), or never triggered.
It is a resampling of the instrument's own recent behaviour, not a forecast.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import charges as ch, greeks as G, intraday as D, market as M, plan as PL  # noqa: E402
from nse_core.timeutil import IST, now_ist, parse_date, parse_hhmm  # noqa: E402

BAR = 5
SLOTS = 75  # 09:15 .. 15:25 bar starts


def slot_of(t: time) -> int:
    return ((t.hour * 60 + t.minute) - (9 * 60 + 15)) // BAR


def build_pool(sessions: dict[str, list[dict]], before: str, n: int) -> tuple[list[list[tuple]], int]:
    days = [d for d in sorted(sessions) if d < before and len(sessions[d]) >= SLOTS - 1][-n:]
    pool = [[] for _ in range(SLOTS)]
    for d in days:
        bars = sessions[d]
        prev = float(bars[0]["open"])
        for b in bars:
            s = slot_of(b["_dt"].time())
            if 0 <= s < SLOTS and prev > 0:
                pool[s].append((float(b["open"]) / prev, float(b["high"]) / prev, float(b["low"]) / prev, float(b["close"]) / prev))
            prev = float(b["close"])
    return pool, len(days)


class Pricer:
    """Maps an underlying price at a slot to the traded instrument's price."""

    def __init__(self, p: dict, day: date, iv: float | None):
        self.opt = p.get("option") if p["instrument"] == "option" else None
        if self.opt:
            self.K = float(self.opt["strike"]); self.ot = self.opt["option_type"].upper()
            self.exp = self.opt["expiry"]; self.iv = (iv or float(self.opt.get("iv") or 0)) / 100
            if not self.iv:
                raise SystemExit("ERROR: option plans need an IV (plan option.iv or --iv)")
        self.day = day

    def value(self, S: float, slot: int) -> float:
        if not self.opt:
            return S
        t = datetime.combine(self.day, time(9, 15), tzinfo=IST) + timedelta(minutes=BAR * (slot + 1))
        T = G.years_to_expiry(self.exp, t)
        return G.bs_price(S, self.K, T, self.iv, opt=self.ot)

    def extremes(self, lo: float, hi: float, slot: int) -> tuple[float, float]:
        a, b = self.value(lo, slot), self.value(hi, slot)
        return min(a, b), max(a, b)


def simulate(p: dict, pool, start_slot: int, end_slot: int, S0: float, pricer: Pricer, entered: bool,
             cutoff_slot: int, replays: int, seed: int, window: int, on_underlying: bool) -> dict:
    rng = random.Random(seed)
    long_ = p["side"] == "long"
    sgn = 1 if long_ else -1
    lv = p.get("underlying_levels") if on_underlying else None
    E = lv["entry"] if lv else p["entry"]; ST = lv["stop"] if lv else p["stop"]; TG = (lv or p).get("target")
    risk_px = abs(p["entry"] - p["stop"])  # in instrument (premium/price) terms
    counts = {"target": 0, "stop": 0, "squareoff": 0, "not_triggered": 0}
    Rs, finals, fan = [], [], {s: [] for s in (start_slot + (end_slot - start_slot) // 3, start_slot + 2 * (end_slot - start_slot) // 3, end_slot)}
    for _ in range(replays):
        S = S0
        inside = entered
        fill = p["entry"] if entered else None
        outcome = None
        for s in range(start_slot, end_slot + 1):
            cands = [x for k in range(max(0, s - window), min(SLOTS, s + window + 1)) for x in pool[k]] if window else pool[s]
            if not cands:
                continue
            o, h, l, c = rng.choice(cands)
            bo, bh, bl, bc = S * o, S * h, S * l, S * c
            if lv is None:  # levels on the instrument itself
                po, (pl, ph) = pricer.value(bo, s), pricer.extremes(bl, bh, s)
            else:
                po, pl, ph = bo, bl, bh
            if not inside:
                if s > cutoff_slot:
                    break
                hit = ph >= E if long_ else pl <= E
                if hit:
                    inside = True
                    gapped = (po > E) if long_ else (po < E)
                    fill_lv = po if gapped else E
                    fill = fill_lv if lv is None else pricer.value(fill_lv, s)
            if inside:
                stop_hit = pl <= ST if long_ else ph >= ST
                tgt_hit = TG is not None and (ph >= TG if long_ else pl <= TG)
                if stop_hit:
                    gap = (po <= ST) if long_ else (po >= ST)
                    exit_lv = po if gap else ST
                    exit_px = exit_lv if lv is None else pricer.value(exit_lv, s)
                    outcome = ("stop", exit_px); S = bc; break
                if tgt_hit:
                    exit_px = TG if lv is None else pricer.value(TG, s)
                    outcome = ("target", exit_px); S = bc; break
            S = bc
            if s in fan:
                fan[s].append(S)
        if not inside:
            counts["not_triggered"] += 1
            finals.append(S)
            continue
        if outcome is None:
            outcome = ("squareoff", pricer.value(S, end_slot))
        counts[outcome[0]] += 1
        entry_px = fill if fill is not None else p["entry"]
        Rs.append(sgn * (outcome[1] - entry_px) / risk_px if risk_px else 0.0)
        finals.append(S)
    n = replays
    trig = n - counts["not_triggered"]
    Rs.sort(); finals.sort()
    q = lambda xs, f: xs[min(len(xs) - 1, int(f * len(xs)))] if xs else None
    return {"replays": n, "p_target": round(100 * counts["target"] / n, 1), "p_stop": round(100 * counts["stop"] / n, 1),
            "p_squareoff": round(100 * counts["squareoff"] / n, 1), "p_not_triggered": round(100 * counts["not_triggered"] / n, 1),
            "p_target_if_triggered": round(100 * counts["target"] / trig, 1) if trig else None,
            "expected_r": round(sum(Rs) / len(Rs), 3) if Rs else None,
            "r_p10": round(q(Rs, 0.1), 2) if Rs else None, "r_median": round(q(Rs, 0.5), 2) if Rs else None,
            "r_p90": round(q(Rs, 0.9), 2) if Rs else None,
            "underlying_at_squareoff": {"p10": round(q(finals, 0.1), 2), "median": round(q(finals, 0.5), 2), "p90": round(q(finals, 0.9), 2)},
            "fan": {f"{(datetime(2000, 1, 1, 9, 15) + timedelta(minutes=BAR * (s + 1))).strftime('%H:%M')}":
                    {"p10": round(q(sorted(v), 0.1), 2), "median": round(q(sorted(v), 0.5), 2), "p90": round(q(sorted(v), 0.9), 2)}
                    for s, v in fan.items() if v}}


def history_replay(p: dict, sessions, before: str, n: int) -> dict | None:
    orr = p.get("opening_range")
    if not orr:
        return None
    mins = int(orr["minutes"]); tr = float(p.get("target_r") or 2.0)
    cutoff = parse_hhmm(p.get("cutoff") or "11:30"); sq = parse_hhmm(p.get("square_off") or "15:15")
    long_ = p["side"] == "long"
    res = {"sessions": 0, "triggered": 0, "target": 0, "stop": 0, "squareoff": 0, "r": []}
    for d in [d for d in sorted(sessions) if d < before][-n:]:
        bars = sessions[d]
        o = D.opening_range(bars, mins)
        if not o or not o["complete"]:
            continue
        res["sessions"] += 1
        hi, lo = o["high"], o["low"]
        entry = None
        for b in bars:
            if D.minutes_from_open(b["_dt"]) < mins or b["_dt"].time() > cutoff:
                continue
            c = float(b["close"])
            if (c > hi) if long_ else (c < lo):
                entry, stop, t0 = c, (lo if long_ else hi), b["_dt"]
                break
        if entry is None:
            continue
        res["triggered"] += 1
        risk = abs(entry - stop); tgt = entry + tr * risk if long_ else entry - tr * risk
        out = None
        for b in bars:
            if b["_dt"] <= t0:
                continue
            if b["_dt"].time() >= sq:
                break
            if (float(b["low"]) <= stop) if long_ else (float(b["high"]) >= stop):
                out = ("stop", -1.0); break
            if (float(b["high"]) >= tgt) if long_ else (float(b["low"]) <= tgt):
                out = ("target", tr); break
        if out is None:
            last = [b for b in bars if b["_dt"].time() < sq][-1]
            r = ((float(last["close"]) - entry) if long_ else (entry - float(last["close"]))) / risk if risk else 0
            out = ("squareoff", r)
        res[out[0]] += 1; res["r"].append(out[1])
    if not res["triggered"]:
        return {**res, "r": None, "avg_r": None}
    res["avg_r"] = round(sum(res["r"]) / len(res["r"]), 3)
    res["win_rate"] = round(100 * sum(1 for x in res["r"] if x > 0) / len(res["r"]), 1)
    res.pop("r")
    return res


def verdict(mc: dict) -> tuple[str, str]:
    er = mc.get("expected_r")
    if er is None:
        return "NO TRADE", "the plan never triggers in most replays"
    if er >= 0.15 and mc["p_target"] >= mc["p_stop"]:
        return "FAVOURABLE", f"expected {er:+.2f}R with target-first odds at least equal to stop-first"
    if er <= -0.1:
        return "UNFAVOURABLE", f"expected {er:+.2f}R: the stop is reached first too often for this target"
    return "COIN FLIP", f"expected {er:+.2f}R: no clear edge from today's position in the day"


def plan_from_args(a) -> dict:
    extra = {}
    if a.instrument == "option":
        extra["option"] = {"strike": a.strike, "option_type": a.option_type, "expiry": a.expiry, "iv": a.iv}
    p = PL.new(a.symbol, a.instrument, a.side, a.entry, a.stop, a.target, created_by="flags", **extra)
    if a.date:
        p["date"] = a.date
    return p


def run(a) -> dict:
    p = plan_from_args(a) if a.entry is not None else PL.load(a.plan)
    day = parse_date(a.date or p.get("date") or now_ist().date().isoformat())
    und = p.get("underlying") or p["symbol"]
    if a.csv_dir:
        path = M.find_csv(a.csv_dir, und)
        if not path:
            raise SystemExit(f"ERROR: no {und}.csv in {a.csv_dir}")
        rows = D.read_intraday_csv(path)
    else:
        from nse_core.dhan_client import DhanClient
        master, _ = M.ensure_master(a.scrip_master)
        inst = D.resolve_intraday(und, master, day, stock_futures=p["instrument"] == "future")
        rows = D.fetch_bars(DhanClient(), inst, day - timedelta(days=int(a.sessions * 1.6) + 5), day, BAR)
    sessions = D.bars_by_session(rows)
    pool, used = build_pool(sessions, day.isoformat(), a.sessions)
    if used < 15:
        raise SystemExit(f"ERROR: only {used} full past sessions of 5-minute bars; need 15+")
    today = sessions.get(day.isoformat(), [])
    if a.now:
        now_t = parse_hhmm(a.now)
    elif today and a.date:
        now_t = (today[-1]["_dt"] + timedelta(minutes=BAR)).time()
    else:
        now_t = now_ist().time()
    upto = [b for b in today if b["_dt"].time() < now_t]
    S0 = a.price or (float(upto[-1]["close"]) if upto else (float(today[0]["open"]) if today else None))
    if S0 is None:
        raise SystemExit("ERROR: no current price: pass --price or bars for the plan date")
    sq = parse_hhmm(p.get("square_off") or "15:15")
    start_slot = max(0, slot_of(now_t)); end_slot = slot_of(sq) - 1
    if start_slot > end_slot:
        raise SystemExit("ERROR: it is already past the square-off time")
    cutoff_slot = slot_of(parse_hhmm(p["cutoff"])) if p.get("cutoff") else end_slot
    pricer = Pricer(p, day, a.iv)
    on_und = bool(p.get("underlying_levels"))
    cur_px = pricer.value(S0, max(0, start_slot - 1))
    long_ = p["side"] == "long"
    entered = p.get("status") in ("triggered", "open") or a.entered
    lvl_now = S0 if on_und else cur_px
    e_lvl = p["underlying_levels"]["entry"] if on_und else p["entry"]
    if not entered and ((lvl_now >= e_lvl) if long_ else (lvl_now <= e_lvl)):
        entered = True
    mc = simulate(p, pool, start_slot, end_slot, S0, pricer, entered, cutoff_slot, a.replays, a.seed, a.window, on_und)
    hist = history_replay(p, sessions, day.isoformat(), a.sessions)
    v, why = verdict(mc)
    qty = (p.get("size") or {}).get("quantity") or p.get("qty")
    money = None
    if qty and mc["expected_r"] is not None:
        risk_rs = abs(p["entry"] - p["stop"]) * qty
        kind = {"future": "future", "option": "option", "equity": "equity", "equity_intraday": "equity_intraday"}[p["instrument"]]
        cost = ch.round_trip(kind, p["entry"], p["stop"], int(qty), p["side"])["total"]
        money = {"qty": qty, "risk_rs": round(risk_rs), "expected_pnl_rs": round(mc["expected_r"] * risk_rs - cost),
                 "charges_rs": round(cost)}
    out = {"plan_id": p.get("id"), "symbol": p["symbol"], "instrument": p["instrument"], "side": p["side"],
           "entry": p["entry"], "stop": p["stop"], "target": p.get("target"), "levels_on": "underlying" if on_und else "instrument",
           "date": day.isoformat(), "now": now_t.strftime("%H:%M"), "underlying_now": round(S0, 2),
           "instrument_now": round(cur_px, 2), "entered": entered, "sessions_in_pool": used, "mc": mc, "history": hist,
           "money": money, "verdict": v, "why": why, "seed": a.seed}
    if a.write and a.entry is None:
        PL.add_section(p, "timemachine", {k: out[k] for k in ("date", "now", "mc", "history", "verdict", "why", "money")},
                       "nse-intraday-time-machine")
        out["plan_written"] = str(PL.save(p, a.plan))
    return out


def to_markdown(d: dict) -> str:
    m = d["mc"]
    L = [f"## Time machine: {d['symbol']} {d['instrument']} {d['side']} at {d['entry']} (stop {d['stop']}, target {d['target']}): **{d['verdict']}**",
         f"{d['why']}. {m['replays']:,} replays of {d['date']} from {d['now']} IST (underlying {d['underlying_now']:,}), "
         f"built from {d['sessions_in_pool']} past sessions; " + ("already in the trade." if d["entered"] else "entry not yet triggered."), "",
         "| Outcome | Odds |", "|---|---|",
         f"| Target first | {m['p_target']}% |", f"| Stop first | {m['p_stop']}% |",
         f"| Open at 15:15 square-off | {m['p_squareoff']}% |", f"| Never triggered | {m['p_not_triggered']}% |", ""]
    if m["expected_r"] is not None:
        L.append(f"Expected {m['expected_r']:+}R (10th percentile {m['r_p10']}R, median {m['r_median']}R, 90th {m['r_p90']}R).")
    u = m["underlying_at_squareoff"]
    L.append(f"Underlying at 15:15: {u['p10']:,} / {u['median']:,} / {u['p90']:,} (10th / median / 90th percentile).")
    if d["money"]:
        mo = d["money"]
        L.append(f"For {mo['qty']} units: risk Rs {mo['risk_rs']:,}, expected P&L about Rs {mo['expected_pnl_rs']:,} after ~Rs {mo['charges_rs']:,} charges.")
    h = d["history"]
    if h:
        if h.get("triggered"):
            L.append(f"\nSame ORB rule on the last {h['sessions']} sessions: triggered {h['triggered']} times, target {h['target']}, "
                     f"stop {h['stop']}, square-off {h['squareoff']}; win rate {h['win_rate']}%, average {h['avg_r']:+}R.")
        else:
            L.append(f"\nSame ORB rule on the last {h['sessions']} sessions: never triggered.")
    L.append("\nA resampling of this instrument's recent days, not a forecast. Gaps through the stop fill at the bar open.")
    if d.get("plan_written"):
        L.append(f"Saved to the plan ({d['plan_written']}). Next: `size.py plan`.")
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--plan", help="plan.json (default ~/.nse-trading/plan.json)")
    p.add_argument("--symbol"); p.add_argument("--instrument", choices=list(PL.INSTRUMENTS), default="future")
    p.add_argument("--side", choices=["long", "short"], default="long")
    p.add_argument("--entry", type=float); p.add_argument("--stop", type=float); p.add_argument("--target", type=float)
    p.add_argument("--strike", type=float); p.add_argument("--option-type", choices=["CE", "PE"]); p.add_argument("--expiry")
    p.add_argument("--iv", type=float, help="option IV in %%")
    p.add_argument("--date"); p.add_argument("--now", help="HH:MM IST"); p.add_argument("--price", type=float)
    p.add_argument("--entered", action="store_true", help="the plan is already filled")
    p.add_argument("--csv-dir"); p.add_argument("--scrip-master")
    p.add_argument("--sessions", type=int, default=60)
    p.add_argument("--replays", type=int, default=10000); p.add_argument("--seed", type=int, default=19)
    p.add_argument("--window", type=int, default=2)
    p.add_argument("--write", action="store_true", help="save the result into the plan")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
