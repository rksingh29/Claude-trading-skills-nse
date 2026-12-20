"""Indian income-tax reference data used by tax.py. Verify before filing.

AS OF December 2026. Sources: Finance Act 2026 / Budget 2026 coverage
(slabs unchanged for FY 2026-27), ICAI Guidance Note on Tax Audit (8th ed.,
Aug 2022) for turnover, Income-tax Act 1961 for FY 2025-26 and the
Income-tax Act 2025 (in force from 1 April 2026; "tax year" replaces
previous year / assessment year) for FY 2026-27 onward.
Override any value with --rules rules.json.
"""

AS_OF = "2026-12"

# Slabs: list of (upper limit, rate). Same for FY 2025-26 and 2026-27.
NEW_REGIME = [(400000, 0.0), (800000, 0.05), (1200000, 0.10), (1600000, 0.15),
              (2000000, 0.20), (2400000, 0.25), (float("inf"), 0.30)]
NEW_REBATE_LIMIT, NEW_REBATE_MAX = 1200000, 60000          # s.87A; not on 111A/112A income
OLD_REGIME = [(250000, 0.0), (500000, 0.05), (1000000, 0.20), (float("inf"), 0.30)]
OLD_REBATE_LIMIT, OLD_REBATE_MAX = 500000, 12500
STD_DEDUCTION = {"new": 75000, "old": 50000}                # salaried only

STCG_111A = 0.20            # listed equity, STT paid, sold on/after 23 Jul 2024
LTCG_112A = 0.125
LTCG_EXEMPT = 125000

SURCHARGE = [(5000000, 0.0), (10000000, 0.10), (20000000, 0.15), (50000000, 0.25), (float("inf"), 0.37)]
SURCHARGE_CAP_NEW = 0.25    # new regime caps at 25%
SURCHARGE_CAP_CG = 0.15     # on 111A/112A income and dividends
CESS = 0.04

AUDIT_TURNOVER = 10_00_00_000     # 44AB(a) when cash receipts and payments are each <= 5%
AUDIT_TURNOVER_CASH = 1_00_00_000
BOOKS_44AA = {"income": 250000, "turnover": 2500000}   # individuals, any of the 3 prior years
PRESUMPTIVE_RATE_DIGITAL = 0.06   # 44AD
ADVANCE_TAX = [("15 Jun", 0.15), ("15 Sep", 0.45), ("15 Dec", 0.75), ("15 Mar", 1.00)]
ADVANCE_TAX_MIN = 10000

CARRY_FORWARD_YEARS = {"non_speculative": 8, "speculative": 4, "capital": 8}

# 1961 Act section -> 2025 Act section (as reported; confirm against the notified Act)
SECTION_MAP = {"44AA": "62", "44AB": "63", "44AD": "58", "72": "112", "73": "113"}

DUE_DATES = {
    "2025-26": {"itr": "ITR-3", "non_audit": "31 Jul 2026 (passed; a belated or revised return may still be possible, check the current deadline)",
                "audit_report": "30 Sep 2026 (CBDT Circular 7/2026 reportedly extended it; check)",
                "audit_return": "31 Oct 2026 (check CBDT extensions)", "act": "Income-tax Act 1961 (AY 2026-27)"},
    "2026-27": {"itr": "ITR-3 equivalent form under the 2025 Act (forms to be notified)",
                "non_audit": "31 Aug 2027 (Budget 2026: non-audit business cases)",
                "audit_report": "30 Sep 2027", "audit_return": "31 Oct 2027",
                "act": "Income-tax Act 2025 (tax year 2026-27)"},
}
