# Event Alpha V11 — Frozen Expanded-Peer S12 Replication Protocol

Frozen on `2026-12-23` **before computing any V11 candidate returns**.

## Objective
Test whether expanding **only** the historical fundamental peer universe (`U3`: existing 121 U0 issuers + 106 CIK-mapped former S&P 500 removals from cached Wikipedia changes, mapped via historical SEC SIC) improves the frozen `S12` working-capital efficiency signal.

## Frozen Rules (Unchanged from V10)
- `S12` formula: `-0.5 * IndustryZ(AR_EXCESS) - 0.5 * IndustryZ(INV_EXCESS)` (2.5%/97.5% winsorized).
- Minimum peers: `10`. Top `20%` selection. Holding: `40` sessions. Missing inventory NEVER zero-filled.
- Execution: 1 full completed XNYS session delay, `15 bps`/side equity, `5 bps`/side ETF, Treasury cash yield minus `50 bps` haircut (zero floor), `8%` vol target, `100%` gross cap.
- `U3` is an **ex-post selected peer sensitivity universe** (peer distributions only; NEVER automatically tradable).
- MSU WRDS strictly excluded (`BLOCKED`).

## Frozen Candidate Matrix
- `V11_0`: Original frozen `S12` (`U0` peers)
- `V11_1`: `S12` with `U3` expanded peers, trading `U0` eligible equities only
- `V11_2`: `S12` with `U3` expanded peers, trading `U1` date-added filtered equities
- `V11_3`: `S12` full historical tradable universe (`DATA_BLOCKED` without prices/delisting proceeds)
- `V11_4`: `80% V9_0 + 20% V11_1`
- `V11_5`: `80% V9_2 + 20% V11_1`

## Frozen Gates
Net Sharpe `>= 1.50`, Session CAGR `>= 10%` (stretch `15%`), Max DD magnitude `<= 15%`, Equity entries `>= 1.50`/ISO week (preferred `1.50–2.00`), Positive expectancy, Positive `1.5x` cost Sharpe.
