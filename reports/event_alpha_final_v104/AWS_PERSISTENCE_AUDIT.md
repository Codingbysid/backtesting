# Event Alpha V9.0 Final — AWS Persistence & Runtime Audit (v1.0.4)

## Root Defect Found in `37b96ae`

`deploy/event_alpha_final/handler.py` previously:
1. Never invoked `persist.py` during cloud invocations.
2. Used a constant `run_id = deterministic_id("aws", phase, ACCOUNT_ID)` across invocations.
3. Accepted unrestricted `event["phase"]` strings (no allowlist).
4. Returned `ok=True` whenever no exception escaped, even on blocking states (`DATA_BLOCKED`, `RECONCILIATION_FAILED`, etc.).

## Implemented Fixes (`deploy/event_alpha_final/`)

### 1. Complete 13-Step Cloud Lifecycle (`handler.py`)
1. `validate_phase(event)` — strict allowlist: `{"update-data", "settle", "daily", "status", "reconcile", "dashboard"}`. `initialize` and `reproduce` are rejected with `ok=False`, `status="CONFIGURATION_MISMATCH"`.
2. Restore runtime bundle (checksum-verified when `restore_bundle=True`).
3. Restore verified account snapshot via `S3StateStore.restore_latest_snapshot()` (raises `MissingSnapshotError` / `StaleSnapshotError` if absent or corrupt; never initializes over/instead of missing remote DB).
4. Verify `account_id == EVENT_ALPHA_V9_FINAL`, `config_hash`, and `activation_utc`.
5. Acquire single-writer lock (`event-alpha-v9-final/locks/writer.lock`, `IfNoneMatch="*"`).
6. Execute requested phase.
7. Run account reconciliation (`phase_reconcile`).
8. Create consistent backup using `sqlite3.Connection.backup()`.
9. Upload versioned snapshot (`snapshots/{run_id}_{sha16}.sqlite`) and verify uploaded SHA-256.
10. Conditionally update `state/current.json` pointer (`IfMatch=prior_etag` or `IfNoneMatch="*"` for initial seed).
11. Confirm persisted pointer matches uploaded snapshot key and SHA-256.
12. Always release writer lock in `finally`.
13. Return structured JSON payload with invocation-specific `run_id` (`aws-{phase}-{utc}-{req_id}-{uuid12}`).

### 2. Failure Propagation
The handler explicitly returns `ok=False` for all blocking/failure states:
- `DATA_BLOCKED`
- `RECONCILIATION_FAILED`
- `PERSISTENCE_FAILED` (conditional-write conflict, lock held, S3 error)
- `CONFIGURATION_MISMATCH` (invalid phase, config/activation mismatch)
- `STALE_SNAPSHOT` (missing snapshot, checksum mismatch, SQLite integrity failure)
- `EXECUTION_REPAIR_REQUIRED` (unhandled exception)

### 3. CCFA Isolation
- `assert_isolated()` rejects `paper_trading.db`, `state/data/`, and any key outside `event-alpha-v9-final/`.
- IAM policy scopes `s3:DeleteObject` strictly to `event-alpha-v9-final/locks/*`.
- `Dockerfile` copies `deploy/event_alpha_final/__init__.py`, `persist.py`, and `handler.py`, with `CMD ["deploy.event_alpha_final.handler.handler"]`.
- No AWS resources were provisioned or mutated during this task.
