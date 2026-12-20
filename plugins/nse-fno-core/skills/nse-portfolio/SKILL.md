---
name: nse-portfolio
description: Read the user's live Dhan account (read-only) — open positions, holdings, fund limits and today's trade book — and feed them to the other NSE skills. Writes nse-exit-manager's positions.json from broker positions (keeping journal stops), shows today's broker P&L, and reconciles Dhan against nse-trade-journal (unlogged positions, trades closed at the broker). Use when the user asks "what are my positions?", "how much am I up today?", "check my open trades", or before running the exit manager or circuit breaker. Never places, modifies or cancels orders.
---

# NSE Portfolio (Dhan, read-only)

Calls only Dhan v2 `GET /positions`, `/holdings`, `/fundlimit` and `/trades`. The Dhan client refuses every other endpoint (orders, exit-all, position convert), so this skill cannot trade.

## Run
```bash
python3 scripts/portfolio.py summary                       # day P&L, open positions, funds, holdings
python3 scripts/portfolio.py positions --write-positions   # -> ~/.nse-trading/positions.json for nse-exit-manager
python3 scripts/portfolio.py reconcile                     # broker vs journal
python3 scripts/portfolio.py reconcile --apply             # close journal trades already flat at Dhan
python3 scripts/portfolio.py holdings --json
```
Credentials: `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN` (or `~/.nse-trading/dhan.env`). Offline: `--from-json` with raw Dhan JSON.

## Hand-offs
- **nse-exit-manager**: `positions --write-positions`, then `check_exits.py --positions ~/.nse-trading/positions.json --live`. Stops and targets come from the open journal trade (tag `sid:<security_id>`, or the same underlying/strike/CE-PE) and from the previous positions file, so trailed stops survive. Positions with no known stop are flagged `needs_stop`.
- **nse-trade-journal**: `reconcile` lists positions open at Dhan but not in the journal (with a ready `journal.py add` command that needs your stop) and journal trades already flat at Dhan (with the average exit fill). `--apply` closes those; it never adds trades by itself.
- **nse-drawdown-circuit-breaker**: reads the journal, so run `reconcile --apply` first and the breaker sees broker exits. `summary` also shows Dhan's own day P&L (gross of charges) for a sanity check.

## Notes
- Dhan P&L is gross; the journal's is net of charges, so they differ by the charges.
- Dhan returns an error instead of an empty list when there are no holdings; that is reported as a note.
- Tokens expire daily. A 401 means generate a new token on web.dhan.co.
