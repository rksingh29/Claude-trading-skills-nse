#!/usr/bin/env python3
"""FII / DII positioning from NSE reports: participant-wise F&O OI and cash flows.

  flows.py --participant-oi reports/fao_participant_oi_*.csv
  flows.py --cash fii_dii.csv
  flows.py --participant-oi reports/*.csv --cash fii_dii.csv --json

Dhan has no flow data. The user downloads, from nseindia.com:
  - All Reports → Derivatives → "F&O - Participant wise Open Interest" (one CSV a day)
  - FII/DII trading activity (cash market, Rs crore), saved as CSV
Ten or more days of participant OI give trends; one day gives a snapshot.
"""
from __future__ import annotations

import argparse
import glob
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import participants as P  # noqa: E402


def oi_section(paths: list[str]) -> dict:
    days = []
    for p in paths:
        rep = P.parse_participant_oi(p)
        if rep["date"] is None:
            raise SystemExit(f"ERROR: cannot tell the date of {p}; keep NSE's file name (…_DDMMYYYY.csv)")
        days.append(rep)
    days.sort(key=lambda r: r["date"])
    hist = []
    for rep in days:
        rec = {"date": rep["date"].isoformat()}
        for who in ("FII", "DII", "Pro", "Client"):
            if who in rep["rows"]:
                rec[who] = {**{k: round(v, 1) if isinstance(v, float) else v for k, v in P.derived(rep["rows"][who]).items()},
                            "fut_idx_long": rep["rows"][who].get("fut_idx_long"),
                            "fut_idx_short": rep["rows"][who].get("fut_idx_short")}
        hist.append(rec)
    last = hist[-1]
    fii = last.get("FII", {})
    out = {"days": len(hist), "latest": last, "history": hist[-10:]}
    if len(hist) >= 2 and "FII" in hist[-2]:
        out["fii_fut_net_change"] = fii["fut_idx_net"] - hist[-2]["FII"]["fut_idx_net"]
        out["fii_opt_bias_change"] = fii["idx_opt_bias"] - hist[-2]["FII"]["idx_opt_bias"]
    if len(hist) >= 6:
        chg = [hist[i]["FII"]["fut_idx_net"] - hist[i - 1]["FII"]["fut_idx_net"] for i in range(1, len(hist)) if "FII" in hist[i] and "FII" in hist[i - 1]]
        if len(chg) >= 5 and statistics.pstdev(chg) > 0:
            out["fii_fut_change_z"] = round((chg[-1] - statistics.mean(chg)) / statistics.pstdev(chg), 2)
        lp = [h["FII"]["fut_idx_long_pct"] for h in hist if "FII" in h and h["FII"]["fut_idx_long_pct"] is not None]
        out["fii_long_pct_5d_ago"] = round(lp[-6], 1) if len(lp) >= 6 else None
    return out


def cash_section(path: str) -> dict:
    rows = P.parse_cash_flows(path)
    if not rows:
        raise SystemExit(f"ERROR: no rows read from {path}")
    def tot(who, n):
        xs = [r.get(f"{who}_net") for r in rows[-n:] if r.get(f"{who}_net") is not None]
        return round(sum(xs), 2) if xs else None
    streak, sign = 0, None
    for r in reversed(rows):
        x = r.get("fii_net")
        if x is None:
            break
        s = x < 0
        if sign is None:
            sign = s
        if s != sign:
            break
        streak += 1
    last = rows[-1]
    return {"latest_date": last["date"].isoformat(), "fii_net": last.get("fii_net"), "dii_net": last.get("dii_net"),
            "fii_5d": tot("fii", 5), "dii_5d": tot("dii", 5), "fii_20d": tot("fii", 20), "dii_20d": tot("dii", 20),
            "fii_streak": {"days": streak, "side": "selling" if sign else "buying"} if sign is not None else None,
            "days": len(rows),
            "history": [{"date": r["date"].isoformat(), "fii_net": r.get("fii_net"), "dii_net": r.get("dii_net")} for r in rows[-10:]]}


def regime(oi: dict | None, cash: dict | None) -> dict:
    parts, reasons = [], []
    if oi and "FII" in oi["latest"]:
        lp = oi["latest"]["FII"]["fut_idx_long_pct"]
        if lp is not None:
            # 50% long = neutral; map 20%..80% long onto 0..100
            parts.append(max(0, min(100, (lp - 20) / 60 * 100)))
            reasons.append(f"FII index futures {lp:.0f}% long")
            if lp <= 20:
                reasons.append("FII extremely short in index futures: crowded, short-covering rallies are sharp")
            elif lp >= 70:
                reasons.append("FII heavily long in index futures")
        b = oi["latest"]["FII"]["idx_opt_bias"]
        reasons.append(f"FII index options bias {'bullish' if b > 0 else 'bearish' if b < 0 else 'flat'} ({b:+,.0f} contracts)")
    if cash and cash.get("fii_20d") is not None:
        f20, d20 = cash["fii_20d"], cash.get("dii_20d") or 0
        net = f20 + d20
        parts.append(max(0, min(100, 50 + net / 400)))  # ±Rs 20,000 cr combined over 20 days ≈ 0/100
        reasons.append(f"20-day cash: FII {f20:+,.0f} cr, DII {d20:+,.0f} cr")
        if f20 < 0 and d20 > -f20 * 0.8:
            reasons.append("DIIs absorbing most FII selling")
    if not parts:
        return {"score": None, "label": "no data"}
    sc = round(sum(parts) / len(parts), 1)
    lab = "Supportive" if sc >= 60 else "Neutral" if sc >= 40 else "Headwind"
    return {"score": sc, "label": lab, "reasons": reasons}


def _cr(x):
    return "-" if x is None else f"{x:+,.0f}"


def to_markdown(d: dict) -> str:
    r = d["regime"]
    L = [f"## FII/DII positioning: **{r['label']}**" + (f" ({r['score']}/100)" if r["score"] is not None else "")]
    L += [f"- {x}" for x in r.get("reasons", [])]
    oi = d.get("participant_oi")
    if oi:
        L += ["", f"### Participant OI, {oi['latest']['date']} ({oi['days']} days loaded)", "",
              "| Participant | Index fut long % | Index fut net | Call net | Put net | Options bias | Stock fut net |",
              "|---|---|---|---|---|---|---|"]
        for who in ("FII", "DII", "Pro", "Client"):
            x = oi["latest"].get(who)
            if x:
                lp = f"{x['fut_idx_long_pct']:.1f}" if x["fut_idx_long_pct"] is not None else "-"
                L.append(f"| {who} | {lp} | {x['fut_idx_net']:+,.0f} | {x['idx_call_net']:+,.0f} | {x['idx_put_net']:+,.0f} | "
                         f"{x['idx_opt_bias']:+,.0f} | {x['fut_stk_net']:+,.0f} |")
        if "fii_fut_net_change" in oi:
            L.append(f"\nFII index futures net changed {oi['fii_fut_net_change']:+,.0f} contracts on the day"
                     + (f" (z-score {oi['fii_fut_change_z']})" if "fii_fut_change_z" in oi else "")
                     + (f"; long share was {oi['fii_long_pct_5d_ago']}% five sessions ago." if oi.get("fii_long_pct_5d_ago") else "."))
        if oi["days"] > 1:
            L += ["", "| Date | FII fut long % | FII fut net | FII options bias |", "|---|---|---|---|"]
            for h in oi["history"]:
                f = h.get("FII")
                if f:
                    L.append(f"| {h['date']} | {f['fut_idx_long_pct']:.1f} | {f['fut_idx_net']:+,.0f} | {f['idx_opt_bias']:+,.0f} |")
    c = d.get("cash")
    if c:
        L += ["", f"### Cash market, Rs crore (to {c['latest_date']})", "",
              "| | Latest | 5 days | 20 days |", "|---|---|---|---|",
              f"| FII/FPI | {_cr(c['fii_net'])} | {_cr(c['fii_5d'])} | {_cr(c['fii_20d'])} |",
              f"| DII | {_cr(c['dii_net'])} | {_cr(c['dii_5d'])} | {_cr(c['dii_20d'])} |"]
        if c["fii_streak"]:
            n = c["fii_streak"]["days"]
            L.append(f"\nFII net {c['fii_streak']['side']} for {n} session{'s' if n != 1 else ''} in a row.")
        if c["days"] < 20:
            L.append(f"Only {c['days']} days in the file, so the 20-day column covers {c['days']}.")
    L.append("\nOptions positions are contract counts; long calls and short puts count as bullish. "
             "Participant data is end of day and published after market hours.")
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--participant-oi", nargs="*", default=[], help="fao_participant_oi CSVs (globs ok)")
    p.add_argument("--cash", help="FII/DII cash activity CSV")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    paths = sorted({x for pat in a.participant_oi for x in (glob.glob(pat) or [pat])})
    if not paths and not a.cash:
        p.error("give --participant-oi files and/or --cash")
    oi = oi_section(paths) if paths else None
    cash = cash_section(a.cash) if a.cash else None
    d = {"participant_oi": oi, "cash": cash, "regime": regime(oi, cash)}
    d["as_of"] = (oi["latest"]["date"] if oi else cash["latest_date"])
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
