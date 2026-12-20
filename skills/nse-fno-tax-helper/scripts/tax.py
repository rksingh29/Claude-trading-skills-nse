#!/usr/bin/env python3
"""Indian tax view of trading results: business income, ICAI turnover, audit check, tax estimate.

  tax.py --fy 2025-26                                    # from the trade journal
  tax.py --fy 2026-27 --pnl broker_pnl.csv --salary 1800000 --regime both
  tax.py --fy 2025-26 --stcg 150000 --ltcg 210000 --bf-fno-loss 80000 --json

Inputs
  journal (default ~/.nse-trading/journal.csv): option/future trades -> F&O,
    equity_intraday -> speculative, equity (delivery) -> capital gains (short-term
    if held < 12 months, else long-term)
  --pnl CSV (any broker P&L export reshaped to): date, category, pnl[, charges]
    category: fno | intraday | stcg | ltcg ; pnl gross of charges if charges given
Classification (unchanged by the 2025 Act):
  F&O = non-speculative business income; intraday equity = speculative business
  income; delivery equity = capital gains (111A / 112A).
Turnover (ICAI Guidance Note, 8th ed.): sum of absolute profit/loss per trade
  (options premium on sale is not added separately).
This is an estimate for planning and for talking to a CA. It is not tax advice.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tax_rules as R  # noqa: E402
from nse_core import journal as J  # noqa: E402
from nse_core.participants import parse_any_date  # noqa: E402
from nse_core.timeutil import parse_date  # noqa: E402


def fy_bounds(fy: str) -> tuple[date, date]:
    y = int(fy[:4])
    return date(y, 4, 1), date(y + 1, 3, 31)


def fy_of(d: date) -> str:
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y}-{str(y + 1)[2:]}"


def from_journal(rows, start, end) -> list[dict]:
    out = []
    for r in J.closed(rows):
        d = parse_date(r["closed_at"])
        if not (start <= d <= end):
            continue
        inst = r.get("instrument", "")
        gross, chg = float(r.get("gross_pnl") or 0), float(r.get("charges") or 0)
        if inst in ("option", "future"):
            cat = "fno"
        elif inst == "equity_intraday":
            cat = "intraday"
        else:
            held = (d - parse_date(r["opened_at"])).days
            cat = "ltcg" if held > 365 else "stcg"
        out.append({"date": d, "category": cat, "gross": gross, "charges": chg})
    return out


def from_csv(path, start, end) -> list[dict]:
    out = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
            d = parse_any_date(r.get("date") or r.get("exit date") or r.get("sell date"))
            if not (start <= d <= end):
                continue
            cat = (r.get("category") or r.get("segment") or "").lower()
            cat = {"f&o": "fno", "fo": "fno", "derivatives": "fno", "speculative": "intraday",
                   "short term": "stcg", "long term": "ltcg"}.get(cat, cat)
            if cat not in ("fno", "intraday", "stcg", "ltcg"):
                raise SystemExit(f"ERROR: unknown category '{cat}' in {path}; use fno, intraday, stcg or ltcg")
            out.append({"date": d, "category": cat, "gross": float(r["pnl"].replace(",", "")),
                        "charges": float((r.get("charges") or "0").replace(",", ""))})
    return out


def slab_tax(income: float, slabs) -> float:
    tax, lo = 0.0, 0.0
    for hi, rate in slabs:
        if income > lo:
            tax += (min(income, hi) - lo) * rate
        lo = hi
    return tax


def surcharge_rate(total: float, regime: str) -> float:
    rate = next(r for hi, r in R.SURCHARGE if total <= hi)
    return min(rate, R.SURCHARGE_CAP_NEW) if regime == "new" else rate


def compute_tax(regime: str, salary: float, other: float, biz: float, spec: float, stcg: float, ltcg: float,
                deductions: float) -> dict:
    sal = max(0.0, salary - (R.STD_DEDUCTION[regime] if salary else 0))
    normal = max(0.0, sal + other + biz + spec - (deductions if regime == "old" else 0))
    ltcg_taxable = max(0.0, ltcg - R.LTCG_EXEMPT)
    slabs = R.NEW_REGIME if regime == "new" else R.OLD_REGIME
    t_normal = slab_tax(normal, slabs)
    # Unused basic exemption can absorb special-rate gains for residents.
    basic = slabs[0][0]
    room = max(0.0, basic - normal)
    st_tax_base = max(0.0, stcg - room); room = max(0.0, room - stcg)
    lt_tax_base = max(0.0, ltcg_taxable - room)
    t_st, t_lt = st_tax_base * R.STCG_111A, lt_tax_base * R.LTCG_112A
    total_income = normal + stcg + ltcg_taxable
    limit, cap = (R.NEW_REBATE_LIMIT, R.NEW_REBATE_MAX) if regime == "new" else (R.OLD_REBATE_LIMIT, R.OLD_REBATE_MAX)
    rebate = 0.0
    if total_income <= limit:
        # new regime: rebate not available against 111A/112A tax
        rebate = min(cap, t_normal if regime == "new" else t_normal + t_st)
    elif regime == "new" and normal > limit and normal - limit < t_normal and stcg + ltcg_taxable == 0:
        rebate = t_normal - (normal - limit)  # marginal relief just above Rs 12 lakh
    base_tax = max(0.0, t_normal + t_st + t_lt - rebate)
    sr = surcharge_rate(total_income, regime)
    sur = (t_normal * sr) + (t_st + t_lt) * min(sr, R.SURCHARGE_CAP_CG) if base_tax else 0.0
    cess = (base_tax + sur) * R.CESS
    return {"regime": regime, "normal_income": round(normal), "stcg_111a": round(stcg), "ltcg_112a_taxable": round(ltcg_taxable),
            "total_income": round(total_income), "tax_on_normal": round(t_normal), "tax_stcg": round(t_st),
            "tax_ltcg": round(t_lt), "rebate_87a": round(rebate), "surcharge": round(sur), "cess": round(cess),
            "total_tax": round(base_tax + sur + cess)}


def run(a) -> dict:
    start, end = fy_bounds(a.fy)
    rules_note = []
    if a.rules:
        for k, v in json.loads(Path(a.rules).read_text()).items():
            setattr(R, k, v); rules_note.append(k)
    rows = from_csv(a.pnl, start, end) if a.pnl else from_journal(J.load(a.journal), start, end)
    seg = {c: {"trades": 0, "gross": 0.0, "charges": 0.0, "turnover": 0.0} for c in ("fno", "intraday", "stcg", "ltcg")}
    for r in rows:
        s = seg[r["category"]]
        s["trades"] += 1; s["gross"] += r["gross"]; s["charges"] += r["charges"]; s["turnover"] += abs(r["gross"])
    fno_net = seg["fno"]["gross"] - seg["fno"]["charges"] - a.expenses
    spec_net = seg["intraday"]["gross"] - seg["intraday"]["charges"]
    stcg = seg["stcg"]["gross"] - seg["stcg"]["charges"] + a.stcg
    ltcg = seg["ltcg"]["gross"] - seg["ltcg"]["charges"] + a.ltcg
    other = a.other_income
    setoff = []
    # brought-forward losses
    bf_fno, bf_spec = a.bf_fno_loss, a.bf_spec_loss
    if bf_spec and spec_net > 0:
        u = min(bf_spec, spec_net); spec_net -= u; bf_spec -= u; setoff.append(f"b/f speculative loss Rs {u:,.0f} against intraday profit")
    if bf_fno:
        for name in ("fno", "spec"):
            cur = fno_net if name == "fno" else spec_net
            if cur > 0 and bf_fno:
                u = min(bf_fno, cur); bf_fno -= u
                if name == "fno":
                    fno_net -= u
                else:
                    spec_net -= u
                setoff.append(f"b/f business loss Rs {u:,.0f} against {'F&O' if name == 'fno' else 'intraday'} profit")
    # current-year losses
    cf = {"non_speculative": 0.0, "speculative": 0.0}
    biz = fno_net
    if spec_net < 0:
        cf["speculative"] = -spec_net; spec_net = 0.0
        setoff.append(f"intraday loss Rs {cf['speculative']:,.0f}: only against speculative profit, carried forward {R.CARRY_FORWARD_YEARS['speculative']} years")
    if biz < 0:
        loss = -biz; biz = 0.0
        if spec_net > 0:
            u = min(loss, spec_net); spec_net -= u; loss -= u; setoff.append(f"F&O loss Rs {u:,.0f} set off against intraday profit")
        for label in ("other", "stcg", "ltcg"):
            if loss <= 0:
                break
            cur = {"other": other, "stcg": stcg, "ltcg": ltcg}[label]
            if cur > 0:
                u = min(loss, cur); loss -= u
                if label == "other":
                    other -= u
                elif label == "stcg":
                    stcg -= u
                else:
                    ltcg -= u
                setoff.append(f"F&O loss Rs {u:,.0f} set off against {'other income' if label == 'other' else label.upper()}")
        if loss > 0:
            cf["non_speculative"] = loss
            setoff.append(f"F&O loss Rs {loss:,.0f} carried forward {R.CARRY_FORWARD_YEARS['non_speculative']} years "
                          "(not against salary; file the return on time to keep it)")
    cf["non_speculative"] += bf_fno; cf["speculative"] += bf_spec
    if stcg < 0 or ltcg < 0:
        setoff.append("capital losses: short-term loss offsets STCG then LTCG; long-term loss only LTCG (8 years)")
    biz_turnover = seg["fno"]["turnover"] + seg["intraday"]["turnover"]
    biz_profit = seg["fno"]["gross"] + seg["intraday"]["gross"] - seg["fno"]["charges"] - seg["intraday"]["charges"] - a.expenses
    limit = R.AUDIT_TURNOVER if not a.cash_heavy else R.AUDIT_TURNOVER_CASH
    audit, why = False, []
    if biz_turnover > limit:
        audit = True; why.append(f"turnover Rs {biz_turnover / 1e7:,.2f} crore above Rs {limit / 1e7:.0f} crore (44AB(a) / s.63)")
    six = R.PRESUMPTIVE_RATE_DIGITAL * biz_turnover
    if a.prior_44ad and biz_profit < six:
        total_pre = a.salary + a.other_income + max(0, biz_profit)
        if total_pre > R.NEW_REGIME[0][0]:
            audit = True
            why.append(f"opted for 44AD in an earlier year and profit is below 6% of turnover (Rs {six:,.0f}) with income above the exemption (44AB(e))")
    if not why:
        why.append(f"turnover within Rs {limit / 1e7:.0f} crore" + ("" if a.prior_44ad else " and no earlier 44AD opt-in"))
    books = biz_turnover > R.BOOKS_44AA["turnover"] or biz_profit > R.BOOKS_44AA["income"]
    regimes = ["new", "old"] if a.regime == "both" else [a.regime]
    taxes = [compute_tax(rg, a.salary, max(0.0, other), max(0.0, biz), max(0.0, spec_net), max(0.0, stcg), max(0.0, ltcg), a.deductions)
             for rg in regimes]
    best = min(taxes, key=lambda t: t["total_tax"])
    net_payable = max(0.0, best["total_tax"] - a.tds)
    adv = [{"by": d, "cumulative": round(net_payable * p)} for d, p in R.ADVANCE_TAX] if net_payable >= R.ADVANCE_TAX_MIN else []
    dd = R.DUE_DATES.get(a.fy, {})
    return {"fy": a.fy, "law": dd.get("act", ""), "source": "pnl csv" if a.pnl else "journal",
            "segments": {k: {kk: round(vv, 2) if isinstance(vv, float) else vv for kk, vv in v.items()} for k, v in seg.items()},
            "fno_net_after_charges_and_expenses": round(seg["fno"]["gross"] - seg["fno"]["charges"] - a.expenses),
            "intraday_net": round(seg["intraday"]["gross"] - seg["intraday"]["charges"]),
            "business_turnover": round(biz_turnover), "audit": {"required": audit, "why": why},
            "books_44aa": books, "setoff": setoff,
            "carry_forward": {k: round(v) for k, v in cf.items()}, "tax": taxes, "best_regime": best["regime"],
            "tds": a.tds, "net_payable": round(net_payable), "advance_tax": adv, "filing": dd,
            "rules_as_of": R.AS_OF, "rules_overridden": rules_note}


def to_markdown(d: dict) -> str:
    s = d["segments"]
    L = [f"## Trading tax view, FY {d['fy']} ({d['law']})", "",
         f"**F&O (non-speculative business): Rs {d['fno_net_after_charges_and_expenses']:,.0f}** net over {s['fno']['trades']} trades; "
         f"**intraday (speculative): Rs {d['intraday_net']:,.0f}**.",
         f"Business turnover (ICAI method): **Rs {d['business_turnover']:,.0f}**. "
         f"Tax audit: **{'REQUIRED' if d['audit']['required'] else 'not required'}** ({'; '.join(d['audit']['why'])}).",
         f"Books of account (44AA): {'maintain them' if d['books_44aa'] else 'not mandatory on these numbers'}.", "",
         "| Segment | Trades | Gross P&L | Charges | Turnover |", "|---|---|---|---|---|"]
    for k, lbl in (("fno", "F&O"), ("intraday", "Intraday equity"), ("stcg", "Delivery < 12m"), ("ltcg", "Delivery 12m+")):
        x = s[k]
        L.append(f"| {lbl} | {x['trades']} | {x['gross']:,.0f} | {x['charges']:,.0f} | {x['turnover']:,.0f} |")
    if d["setoff"]:
        L += ["", "Set-off:"] + [f"- {x}" for x in d["setoff"]]
    if any(d["carry_forward"].values()):
        L.append(f"\nCarry forward: business loss Rs {d['carry_forward']['non_speculative']:,.0f}, "
                 f"speculative loss Rs {d['carry_forward']['speculative']:,.0f}.")
    L += ["", "| Regime | Total income | Slab tax | STCG | LTCG | Rebate | Surcharge | Cess | Total tax |", "|---|---|---|---|---|---|---|---|---|"]
    for t in d["tax"]:
        L.append(f"| {t['regime']} | {t['total_income']:,} | {t['tax_on_normal']:,} | {t['tax_stcg']:,} | {t['tax_ltcg']:,} | "
                 f"{t['rebate_87a']:,} | {t['surcharge']:,} | {t['cess']:,} | **{t['total_tax']:,}** |")
    L.append(f"\nCheaper: {d['best_regime']} regime. After TDS Rs {d['tds']:,.0f}: Rs {d['net_payable']:,.0f} payable.")
    if d["advance_tax"]:
        L.append("Advance tax (cumulative): " + ", ".join(f"{x['by']} Rs {x['cumulative']:,}" for x in d["advance_tax"]))
    f = d["filing"]
    if f:
        L.append(f"\nFiling: {f['itr']}; due {f['non_audit']} without audit, audit report {f['audit_report']}, return {f['audit_return']} with audit.")
    L.append(f"\nRules as of {d['rules_as_of']}. An estimate for planning and for your CA, not tax advice.")
    return "\n".join(L)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--fy", required=True, help="financial year, e.g. 2025-26")
    p.add_argument("--journal"); p.add_argument("--pnl", help="broker P&L CSV: date,category,pnl[,charges]")
    p.add_argument("--salary", type=float, default=0); p.add_argument("--other-income", type=float, default=0)
    p.add_argument("--stcg", type=float, default=0, help="extra 111A gains not in the file")
    p.add_argument("--ltcg", type=float, default=0, help="extra 112A gains not in the file")
    p.add_argument("--expenses", type=float, default=0, help="trading expenses: data, internet, software, advisory")
    p.add_argument("--bf-fno-loss", type=float, default=0); p.add_argument("--bf-spec-loss", type=float, default=0)
    p.add_argument("--deductions", type=float, default=0, help="old regime: 80C, 80D ...")
    p.add_argument("--tds", type=float, default=0)
    p.add_argument("--regime", choices=["new", "old", "both"], default="both")
    p.add_argument("--prior-44ad", action="store_true", help="opted for 44AD in any of the last 5 years")
    p.add_argument("--cash-heavy", action="store_true", help="cash receipts or payments above 5%%")
    p.add_argument("--rules", help="JSON overriding tax_rules values")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    d = run(a)
    print(json.dumps(d, indent=2, default=str) if a.json else to_markdown(d))


if __name__ == "__main__":
    main()
