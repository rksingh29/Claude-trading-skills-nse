"""CSV/JSON helpers and the option-chain CSV contract shared by skills."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from .dhan_client import CHAIN_COLUMNS


def read_csv(path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{k.strip(): (v.strip() if isinstance(v, str) else v) for k, v in row.items()}
                for row in csv.DictReader(f)]


def write_csv(path, rows: list[dict], columns: list[str] | None = None) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    columns = columns or (list(rows[0].keys()) if rows else [])
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def write_json(path, obj) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, indent=2, default=str), encoding="utf-8")


def save_chain(path, chain: dict) -> None:
    """Chain CSV: one row per strike x CE/PE, with spot repeated on every row."""
    rows = [{**r, "spot": chain["spot"]} for r in chain["rows"]]
    write_csv(path, rows, ["spot"] + CHAIN_COLUMNS)


def load_chain(path) -> dict:
    """Read a chain CSV (ours, or any export with strike/option_type/ltp columns)."""
    raw = read_csv(path)
    if not raw:
        raise ValueError(f"{path} is empty")
    alias = {"type": "option_type", "opt": "option_type", "right": "option_type",
             "last_price": "ltp", "close": "ltp", "implied_volatility": "iv", "open_interest": "oi"}
    rows, spot, expiry = [], None, None
    for r in raw:
        r = {alias.get(k.lower(), k.lower()): v for k, v in r.items()}
        def num(k):
            v = r.get(k)
            try:
                return float(v) if v not in (None, "", "None") else None
            except ValueError:
                return None
        ot = str(r.get("option_type", "")).upper()
        ot = {"CALL": "CE", "C": "CE", "PUT": "PE", "P": "PE"}.get(ot, ot)
        iv = num("iv")
        if iv is not None and iv > 1.5:
            iv /= 100.0
        rows.append({**{c: num(c) for c in CHAIN_COLUMNS if c not in ("expiry", "option_type", "security_id")},
                     "iv": iv, "option_type": ot, "expiry": r.get("expiry"),
                     "security_id": r.get("security_id")})
        spot = spot or num("spot")
        expiry = expiry or r.get("expiry")
    return {"spot": spot, "expiry": expiry, "rows": rows}
