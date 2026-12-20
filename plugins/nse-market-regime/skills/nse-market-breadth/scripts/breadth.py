#!/usr/bin/env python3
"""NSE market breadth from daily candles over a stock universe.

  breadth.py --universe ind_nifty500list.csv            # NSE constituents file
  breadth.py --universe fno --scrip-master master.csv   # NSE F&O stocks from the Dhan master
  breadth.py --universe nifty500.csv --data-dir candles/ --no-dhan --json

Dhan has no breadth endpoint, so this pulls one daily series per stock
(cached in ~/.nse-trading/cache/daily, so later runs fetch only new days).
Reports advances/declines, % above 20/50/200-day SMA, 52-week highs and lows,
their recent history, a 0-100 breadth score, a breadth thrust check and an
index/breadth divergence check.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import indicators as I, market as M  # noqa: E402


def per_symbol(rows: list[dict]) -> dict:
    c = M.closes(rows)
    hi = [float(r["high"]) for r in rows]
    lo = [float(r["low"]) for r in rows]
    return {"dates": [r["date"] for r in rows], "close": c,
            "sma20": I.sma(c, 20), "sma50": I.sma(c, 50), "sma200": I.sma(c, 200),
            "hh252": I.rolling_max(hi, 252), "ll252": I.rolling_min(lo, 252)}


def daily_stats(series: dict[str, dict], dates: list[str]) -> list[dict]:
    idx = {s: {d: i for i, d in enumerate(v["dates"])} for s, v in series.items()}
    out = []
    for d in dates:
        adv = dec = unch = 0
        above = {20: [0, 0], 50: [0, 0], 200: [0, 0]}
        nh = nl = 0
        for s, v in series.items():
            i = idx[s].get(d)
            if i is None or i == 0:
                continue
            c, pc = v["close"][i], v["close"][i - 1]
            if c > pc:
                adv += 1
            elif c < pc:
                dec += 1
            else:
                unch += 1
            for n in (20, 50, 200):
                m = v[f"sma{n}"][i]
                if m is not None:
                    above[n][1] += 1
                    above[n][0] += c > m
            if v["hh252"][i] is not None:
                # new high/low: today's bar set the 252-day extreme
                prev_hh = v["hh252"][i - 1] if v["hh252"][i - 1] is not None else float("inf")
                prev_ll = v["ll252"][i - 1] if v["ll252"][i - 1] is not None else float("-inf")
                nh += v["hh252"][i] > prev_hh
                nl += v["ll252"][i] < prev_ll
        out.append({"date": d, "advances": adv, "declines": dec, "unchanged": unch,
                    "ad_ratio": round(adv / dec, 2) if dec else None,
                    **{f"pct_above_{n}": round(100 * a / t, 1) if t else None for n, (a, t) in above.items()},
                    "new_highs": nh, "new_lows": nl})
    return out


def score(today: dict, hist: list[dict]) -> tuple[float, dict]:
    last10 = hist[-10:]
    a10 = sum(h["advances"] for h in last10); d10 = sum(h["declines"] for h in last10)
    ad10 = a10 / (a10 + d10) if a10 + d10 else 0.5
    nhnl = today["new_highs"] + today["new_lows"]
    nh_share = sum(h["new_highs"] for h in last10) / max(1, sum(h["new_highs"] + h["new_lows"] for h in last10))
    parts = {
        "pct_above_200": (today["pct_above_200"] or 0, 30),
        "pct_above_50": (today["pct_above_50"] or 0, 25),
        "pct_above_20": (today["pct_above_20"] or 0, 15),
        "new_high_share_10d": (100 * nh_share if nhnl or last10 else 50, 15),
        "adv_share_10d": (100 * ad10, 15),
    }
    tot = sum(v * w for v, w in parts.values()) / sum(w for _, w in parts.values())
    return round(tot, 1), {k: round(v, 1) for k, (v, _) in parts.items()}


def label(s: float) -> str:
    return ("Strong" if s >= 70 else "Healthy" if s >= 55 else "Mixed" if s >= 40
            else "Weak" if s >= 25 else "Washed out")


def thrust(hist: list[dict]) -> dict:
    """Zweig-style thrust: 10-day EMA of adv/(adv+dec) goes from <40% to >61.5% within 10 sessions."""
    share = [h["advances"] / (h["advances"] + h["declines"]) if h["advances"] + h["declines"] else 0.5 for h in hist]
    e = I.ema(share, 10)
    fired = None
    for i in range(len(e)):
        if e[i] is not None and e[i] > 0.615:
            window = [x for x in e[max(0, i - 10):i] if x is not None]
            if window and min(window) < 0.40:
                fired = hist[i]["date"]
    return {"latest_ema10_adv_share": round(100 * e[-1], 1) if e and e[-1] is not None else None,
            "last_thrust_date": fired}


def divergence(index_rows: list[dict], hist: list[dict]) -> str | None:
    if not index_rows or len(hist) < 15:
        return None
    c = M.closes(index_rows)
    if len(c) < 21:
        return None
    near_high = c[-1] >= 0.99 * max(c[-20:])
    near_low = c[-1] <= 1.01 * min(c[-20:])
    p50 = [h["pct_above_50"] for h in hist if h["pct_above_50"] is not None]
    if len(p50) < 11:
        return None
    falling, rising = p50[-1] < p50[-11] - 5, p50[-1] > p50[-11] + 5
    if near_high and falling:
        return (f"Bearish divergence: index near its 20-day high while % above 50-DMA fell "
                f"{p50[-11]:.0f}% -> {p50[-1]:.0f}% in 10 sessions (fewer stocks carrying the index)")
    if near_low and rising:
        return (f"Bullish divergence: index near its 20-day low while % above 50-DMA rose "
                f"{p50[-11]:.0f}% -> {p50[-1]:.0f}%")
    return None


def run(a) -> dict:
    src = M.source_from_args(a, need_master=(a.universe == "fno"))
    if a.universe == "fno":
        if not src.master_rows:
            raise SystemExit("ERROR: --universe fno needs the Dhan instrument master (--scrip-master)")
        symbols = M.fno_stocks(src.master_rows)
    else:
        symbols = M.load_universe(a.universe)
    if a.limit:
        symbols = symbols[:a.limit]
    series, missing = {}, []
    for i, s in enumerate(symbols, 1):
        try:
            rows = src.daily(s, days=a.history + 400)
        except Exception as e:  # one bad symbol shouldn't stop a 500-stock run
            missing.append(f"{s} ({e.__class__.__name__})")
            continue
        if len(rows) >= 2:
            series[s] = per_symbol(rows)
        if not a.json and i % 100 == 0:
            print(f"  ...{i}/{len(symbols)}", file=sys.stderr)
    if not series:
        raise SystemExit("ERROR: no candles loaded. " + "; ".join(src.notes[:3]))
    all_dates = sorted({d for v in series.values() for d in v["dates"]})
    # only count dates where most of the universe traded (skips partial last rows)
    counts = {}
    for v in series.values():
        for d in v["dates"]:
            counts[d] = counts.get(d, 0) + 1
    dates = [d for d in all_dates if counts[d] >= 0.8 * len(series)][-a.history:]
    hist = daily_stats(series, dates)
    today = hist[-1]
    sc, parts = score(today, hist)
    idx_rows = []
    try:
        idx_rows = src.daily(a.index, days=60)
    except Exception as e:
        src.notes.append(f"{a.index} candles unavailable for divergence check ({e.__class__.__name__})")
    p50 = [h["pct_above_50"] for h in hist]
    out = {
        "as_of": today["date"], "universe": a.universe, "stocks_used": len(series),
        "stocks_missing": len(missing), "today": today,
        "trend_pct_above_50": {"5d_ago": p50[-6] if len(p50) > 5 else None,
                               "20d_ago": p50[-21] if len(p50) > 20 else None, "now": p50[-1]},
        "net_new_highs_10d": sum(h["new_highs"] - h["new_lows"] for h in hist[-10:]),
        "thrust": thrust(hist), "divergence": divergence(idx_rows, hist),
        "regime": {"score": sc, "label": label(sc), "components": parts},
        "history": hist[-a.show:], "notes": src.notes + ([f"missing: {', '.join(missing[:15])}"
                                                           + (" ..." if len(missing) > 15 else "")] if missing else []),
    }
    return out


def to_markdown(d: dict) -> str:
    t, r = d["today"], d["regime"]
    L = [f"## NSE breadth {d['as_of']}: **{r['label']}** ({r['score']}/100)",
         f"Universe {d['universe']}: {d['stocks_used']} stocks" + (f", {d['stocks_missing']} missing" if d["stocks_missing"] else ""), "",
         f"- Advances {t['advances']}, declines {t['declines']}, unchanged {t['unchanged']} (A/D {t['ad_ratio']})",
         f"- Above 20-DMA {t['pct_above_20']}%, 50-DMA {t['pct_above_50']}%, 200-DMA {t['pct_above_200']}%",
         f"- 52-week highs {t['new_highs']}, lows {t['new_lows']}; net new highs over 10 days {d['net_new_highs_10d']}",
         f"- % above 50-DMA: 20 days ago {d['trend_pct_above_50']['20d_ago']}, 5 days ago {d['trend_pct_above_50']['5d_ago']}, now {d['trend_pct_above_50']['now']}",
         f"- 10-day EMA of advancing share {d['thrust']['latest_ema10_adv_share']}%"
         + (f"; breadth thrust fired {d['thrust']['last_thrust_date']}" if d["thrust"]["last_thrust_date"] else "")]
    if d["divergence"]:
        L.append(f"- **{d['divergence']}**")
    L += ["", "| Date | Adv | Dec | >20 | >50 | >200 | NH | NL |", "|---|---|---|---|---|---|---|---|"]
    for h in d["history"]:
        L.append(f"| {h['date']} | {h['advances']} | {h['declines']} | {h['pct_above_20']} | {h['pct_above_50']} | "
                 f"{h['pct_above_200']} | {h['new_highs']} | {h['new_lows']} |")
    if d["notes"]:
        L += ["", "Notes: " + " | ".join(d["notes"])]
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--universe", required=True, help="constituents CSV, symbols file, or 'fno'")
    p.add_argument("--index", default="NIFTY 500", help="index for the divergence check")
    p.add_argument("--history", type=int, default=60, help="sessions of breadth history to compute")
    p.add_argument("--show", type=int, default=10, help="history rows to print")
    p.add_argument("--limit", type=int, help="use only the first N symbols (testing)")
    p.add_argument("--json", action="store_true")
    M.add_source_args(p)
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
