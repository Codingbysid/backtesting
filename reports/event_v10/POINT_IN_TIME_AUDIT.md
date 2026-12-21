# Event Alpha V10 — Point-in-Time Availability Audit

- Snapshots checked: `5575`
- Snapshots satisfying `known_at < execution_timestamp_utc`: `100.00%`
- Amendment vintages (`10-K/A`, `10-Q/A`) tracked separately: `71`
- Filing lag (`decision_date - period_end`): median `34.0` days, p90 `54.0` days, max `310` days

## Timing Rule (Frozen)

- Availability timestamp `known_at` uses exact SEC `acceptanceDateTime` converted to UTC when available, and conservatively `23:59:59 ET` on `filing_date` when missing.
- One full completed XNYS trading session is enforced between `known_at` and earliest execution (`09:30 ET` next open).
- Early-close sessions (`13:00 ET`) and Daylight Saving Time transitions (`America/New_York`) are handled explicitly.
- Accounting `period_end` is NEVER used as information availability date.
