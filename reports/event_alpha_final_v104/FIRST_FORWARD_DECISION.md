# Event Alpha V9.0 Final — First Valid Forward Paper Decision (`v1.0.4`)

**Status:** **`PENDING`** (generated pre-open for `2026-12-28`, NOT settled prematurely).

## Account & Provenance Snapshot

| Field | Value |
|---|---|
| Account ID | `EVENT_ALPHA_V9_FINAL` |
| Activation Timestamp | `2026-12-25T09:02:18+00:00` |
| Decision ID | `6957c2a389d537d5c705dad33ae67add9379a9703e947519723d63e81a0a3f48` |
| Revision | `2` (engine `1.0.4`, mode `PREOPEN_FIXED`) |
| Latest Completed Session | `2026-12-24` |
| Next Eligible Execution | `2026-12-28` (`09:30 America/New_York`) |
| NAV / Cash | `$100,000.00` / `$100,000.00` |
| Open Positions / Fills | `0` / `0` |
| Total Pending Target Rows | `126` (`2` positive targets, `124` zero-weight/exit targets) |
| Gross Exposure | `59.2368%` (`<= 100.0%` cap) |
| Estimated Transaction Costs | **`$29.62`** (`5 bps` ETF one-way) |

## Positive Executable Pending Orders (`2026-12-28` Open)

| Ticker | Sleeve | Weight | Notional | Est. Fee | Status | Execution |
|---|---|---:|---:|---:|---|---|
| `DBC` | `ETF` | `17.8292%` | `$17,829.22` | `$8.91` | `PENDING` | `2026-12-28` |
| `UUP` | `ETF` | `41.4076%` | `$41,407.62` | `$20.70` | `PENDING` | `2026-12-28` |

## Preserved Historical Blocked Orders (Untouched)

| Ticker | Sleeve | Weight | Status | Original Execution |
|---|---|---:|---|---|
| `DBC` | `ETF` | `14.1228%` | `BLOCKED_AUDIT` | `2026-12-28` |
| `UUP` | `ETF` | `44.8855%` | `BLOCKED_AUDIT` | `2026-12-28` |

## Data Health & Missing Securities
- `prices`: `PARTIAL_DATA` through `2026-12-24`. Missing: `AVB` (last `2026-08-14`), `EA` (last `2026-08-04`), `EQR` (last `2026-08-17`). No substitution performed.
- `rates`: `OK` (`2026-12-24`, `246` Treasury rows).
- `filings`: `OK` (`2026-12-26T17:46:35Z`, `0` errors, `0` new Form 4 / 8-K rows since last refresh).
- `reconciliation`: `OK` (`reconciled=true`).

## Disposable Copy Verification (7/7 Passed)
1. Blocked DBC/UUP orders preserved as `BLOCKED_AUDIT`: `PASS`
2. Replacement decision received new revision ID (`revision=2`): `PASS`
3. Repeated refresh is idempotent (`idempotent=True`, identical `decision_id`): `PASS`
4. Gross exposure `<= 100%` (`59.2368%`): `PASS`
5. Estimated transaction costs (`$29.62`) funded by cash (`$100,000`): `PASS`
6. No unsupported opening fills (`0` fills): `PASS`
7. Cash (`$100,000`) and holdings (`0`) preserved: `PASS`
