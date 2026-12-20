"""Parsers for NSE reports the user downloads (Dhan has no flow data).

1. Participant-wise open interest, one file per day, from NSE "F&O - Reports":
   fao_participant_oi_DDMMYYYY.csv. First line is a title, second the header:
   Client Type, Future Index Long, Future Index Short, Future Stock Long, ...
   Option Index Call Long, Option Index Put Long, Option Index Call Short,
   Option Index Put Short, ..., Total Long Contracts, Total Short Contracts.
   Rows: Client, DII, FII, Pro, TOTAL.
2. FII/DII cash market activity: any CSV with date, category (FII/FPI or DII),
   buy, sell and net value in Rs crore. NSE's own export and the common
   "Date,FII Net,DII Net" layout are both accepted.
"""
from __future__ import annotations

import csv
import io as _io
import re
from datetime import date, datetime
from pathlib import Path

CLIENTS = ("Client", "DII", "FII", "Pro")
_FIELD = {
    "future index long": "fut_idx_long", "future index short": "fut_idx_short",
    "future stock long": "fut_stk_long", "future stock short": "fut_stk_short",
    "option index call long": "opt_idx_call_long", "option index put long": "opt_idx_put_long",
    "option index call short": "opt_idx_call_short", "option index put short": "opt_idx_put_short",
    "option stock call long": "opt_stk_call_long", "option stock put long": "opt_stk_put_long",
    "option stock call short": "opt_stk_call_short", "option stock put short": "opt_stk_put_short",
    "total long contracts": "total_long", "total short contracts": "total_short",
}
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _num(s) -> float:
    s = str(s).replace(",", "").replace("\t", "").strip()
    return float(s) if s not in ("", "-") else 0.0


def parse_any_date(s: str) -> date:
    s = str(s).strip()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y", "%d %b %Y", "%d%m%Y", "%d-%B-%Y", "%b %d, %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"unrecognised date '{s}'")


def date_from_text(text: str) -> date | None:
    m = re.search(r"(\d{1,2})[ -]([A-Za-z]{3})[A-Za-z]*[ ,-]+(\d{4})", text)
    if m and m.group(2).lower() in _MONTHS:
        return date(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1)))
    m = re.search(r"(\d{2})(\d{2})(20\d{2})", text)
    if m:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return None


def parse_participant_oi(path) -> dict:
    """Return {'date': date|None, 'rows': {'FII': {...}, 'DII': {...}, ...}}."""
    text = Path(path).read_text(encoding="utf-8-sig")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    hdr_i = next(i for i, ln in enumerate(lines) if ln.lower().lstrip('"').startswith("client type"))
    title = " ".join(lines[:hdr_i])
    d = date_from_text(title) or date_from_text(Path(path).name)
    reader = csv.reader(_io.StringIO("\n".join(lines[hdr_i:])))
    header = [h.strip().lower() for h in next(reader)]
    rows = {}
    for rec in reader:
        if not rec or not rec[0].strip():
            continue
        name = rec[0].strip()
        key = "TOTAL" if name.upper() == "TOTAL" else next((c for c in CLIENTS if c.upper() == name.upper()), name)
        rows[key] = {_FIELD[h]: _num(v) for h, v in zip(header[1:], rec[1:]) if h in _FIELD}
    return {"date": d, "rows": rows}


def derived(r: dict) -> dict:
    """Net positions and ratios for one participant row."""
    fl, fs = r.get("fut_idx_long", 0), r.get("fut_idx_short", 0)
    cl, cs = r.get("opt_idx_call_long", 0), r.get("opt_idx_call_short", 0)
    pl, ps = r.get("opt_idx_put_long", 0), r.get("opt_idx_put_short", 0)
    return {
        "fut_idx_net": fl - fs,
        "fut_idx_long_pct": 100 * fl / (fl + fs) if fl + fs else None,
        "idx_call_net": cl - cs, "idx_put_net": pl - ps,
        # Bullish option exposure: long calls + short puts minus the opposite.
        "idx_opt_bias": (cl - cs) - (pl - ps),
        "fut_stk_net": r.get("fut_stk_long", 0) - r.get("fut_stk_short", 0),
    }


def parse_cash_flows(path) -> list[dict]:
    """Return [{'date', 'fii_net', 'dii_net', 'fii_buy', ...}] sorted by date (Rs crore)."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        raw = [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]
    by_day: dict[date, dict] = {}
    for r in raw:
        dk = next((k for k in r if k in ("date", "trade date", "tradedate")), None)
        if not dk or not r[dk]:
            continue
        d = parse_any_date(r[dk])
        rec = by_day.setdefault(d, {"date": d})
        cat = (r.get("category") or "").upper()
        if cat:  # long format: one row per category
            who = "fii" if ("FII" in cat or "FPI" in cat) else "dii" if "DII" in cat else None
            if not who:
                continue
            for src, dst in (("buyvalue", "buy"), ("buy value", "buy"), ("gross purchase", "buy"),
                             ("sellvalue", "sell"), ("sell value", "sell"), ("gross sales", "sell"),
                             ("netvalue", "net"), ("net value", "net"), ("net purchase / sales", "net")):
                for k in r:
                    if k.startswith(src) and r[k]:
                        rec[f"{who}_{dst}"] = _num(r[k])
            if f"{who}_net" not in rec and f"{who}_buy" in rec and f"{who}_sell" in rec:
                rec[f"{who}_net"] = rec[f"{who}_buy"] - rec[f"{who}_sell"]
        else:  # wide format
            for k, v in r.items():
                if not v:
                    continue
                who = "fii" if ("fii" in k or "fpi" in k) else "dii" if "dii" in k else None
                if not who:
                    continue
                kind = ("net" if "net" in k else "buy" if ("buy" in k or "purchase" in k)
                        else "sell" if ("sell" in k or "sales" in k) else "net")
                rec[f"{who}_{kind}"] = _num(v)
    return [by_day[d] for d in sorted(by_day)]
