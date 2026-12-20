#!/usr/bin/env python3
"""Fetch a live option chain from Dhan and save it as chain CSV.

  fetch_chain.py --underlying NIFTY --expiry nearest --out nifty_chain.csv
  fetch_chain.py --underlying BANKNIFTY --expiry 2026-12-29 --out bn.csv
  fetch_chain.py --underlying NIFTY --list-expiries

Needs DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN. Index underlyings only; for a
stock pass --security-id and --segment NSE_EQ (id from the Dhan instrument master).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nse_core import contracts, io  # noqa: E402
from nse_core.dhan_client import DhanClient, DhanError  # noqa: E402


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--underlying", required=True)
    p.add_argument("--expiry", default="nearest", help="YYYY-MM-DD, nearest, next, or monthly")
    p.add_argument("--security-id", type=int); p.add_argument("--segment", default="IDX_I")
    p.add_argument("--out"); p.add_argument("--list-expiries", action="store_true")
    a = p.parse_args(argv)

    sid = a.security_id or contracts.spec(a.underlying).security_id
    try:
        c = DhanClient()
        exps = c.expiry_list(sid, a.segment)
        if a.list_expiries:
            print("\n".join(exps)); return
        if a.expiry == "nearest":
            exp = exps[0]
        elif a.expiry == "next":
            exp = exps[1]
        elif a.expiry == "monthly":
            from collections import defaultdict
            by_m = defaultdict(list)
            for e in exps:
                by_m[e[:7]].append(e)
            exp = max(by_m[exps[0][:7]])
        else:
            exp = a.expiry
        chain = c.option_chain(sid, exp, a.segment)
    except DhanError as e:
        raise SystemExit(f"ERROR: {e}")
    out = a.out or f"{a.underlying.lower()}_{exp}_chain.csv"
    io.save_chain(out, chain)
    print(f"Saved {len(chain['rows'])} rows, spot {chain['spot']}, expiry {exp} -> {out}")


if __name__ == "__main__":
    main()
