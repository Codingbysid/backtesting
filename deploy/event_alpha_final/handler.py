"""AWS Lambda entry point for the isolated Event Alpha V9.0 paper job (v1.0.4)."""

from __future__ import annotations

import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from deploy.event_alpha_final.persist import (
    ConditionalWriteConflictError,
    MissingSnapshotError,
    PersistenceError,
    S3StateStore,
    StaleSnapshotError,
    WriterLockHeldError,
)
from src.event_alpha_final.config import ACCOUNT_ID, DB_PATH, config_hash, load_config
from src.event_alpha_final.ledger import connect_database
from src.event_alpha_final.runner import account_snapshot, main, phase_reconcile

ALLOWED_PHASES = {
    "update-data",
    "settle",
    "daily",
    "status",
    "reconcile",
    "dashboard",
}

FAILURE_STATUSES = {
    "DATA_BLOCKED",
    "RECONCILIATION_FAILED",
    "PERSISTENCE_FAILED",
    "CONFIGURATION_MISMATCH",
    "STALE_SNAPSHOT",
    "EXECUTION_REPAIR_REQUIRED",
}


def validate_phase(event: Any) -> str:
    if not isinstance(event, dict):
        raise ValueError("Invalid event")
    phase = event.get("phase")
    if phase not in ALLOWED_PHASES:
        raise ValueError("Unsupported scheduled phase")
    return str(phase)


def generate_run_id(phase: str, context: Any = None) -> str:
    """Invocation-specific run ID (never constant for same phase/account)."""
    req_id = str(getattr(context, "aws_request_id", "") or "").strip()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    nonce = uuid.uuid4().hex[:12]
    suffix = f"{req_id[:8]}-{nonce}" if req_id else nonce
    return f"aws-{phase}-{stamp}-{suffix}"


def run_phase(phase: str) -> int:
    return main(["--phase", phase])


def _default_store() -> S3StateStore | None:
    bucket = os.environ.get("EVENT_ALPHA_BUCKET", "").strip()
    if not bucket:
        return None
    import boto3

    prefix = os.environ.get("EVENT_ALPHA_PREFIX", "event-alpha-v9-final/").strip()
    return S3StateStore(boto3.client("s3"), bucket=bucket, prefix=prefix)


def _verify_account_identity(db_path: Path, expected_activation_utc: str | None = None) -> dict[str, Any]:
    cfg = load_config()
    expected_cfg_hash = config_hash(cfg)
    conn = connect_database(db_path)
    try:
        row = conn.execute("SELECT * FROM account WHERE account_id=?", (ACCOUNT_ID,)).fetchone()
        if row is None:
            raise ValueError(f"CONFIGURATION_MISMATCH: missing account {ACCOUNT_ID}")
        if str(row["config_hash"]) != expected_cfg_hash:
            raise ValueError("CONFIGURATION_MISMATCH: config_hash mismatch")
        if expected_activation_utc and str(row["activation_utc"]) != str(expected_activation_utc):
            raise ValueError("CONFIGURATION_MISMATCH: activation_utc mismatch")
        return dict(row)
    finally:
        conn.close()


def _response(
    *,
    ok: bool,
    status: str,
    run_id: str,
    phase: str | None,
    snap: dict[str, Any] | None = None,
    persisted: dict[str, Any] | None = None,
    error_message: str | None = None,
) -> dict[str, Any]:
    snap = snap or {}
    return {
        "ok": bool(ok),
        "status": status,
        "run_id": run_id,
        "phase": phase,
        "account_id": ACCOUNT_ID,
        "latest_session": (snap.get("signals") or {}).get("latest_session"),
        "last_settled_session": (snap.get("health") or {}).get("last_settled_session"),
        "nav": snap.get("nav"),
        "pending_orders": snap.get("pending_order_count"),
        "fills": len(snap.get("recent_fills") or []),
        "reconciliation_status": (snap.get("health") or {}).get("reconciliation"),
        "data_status": (snap.get("health") or {}).get("price_status"),
        "persisted_snapshot_key": None if not persisted else persisted.get("snapshot_key"),
        "persisted_sha256": None if not persisted else persisted.get("sha256"),
        "error_message": error_message,
        "real_money": False,
    }


def handler(
    event: Any,
    context: Any = None,
    *,
    store: S3StateStore | None = None,
    db_path: Path | None = None,
    phase_executor=None,
    reconciler=None,
    expected_activation_utc: str | None = None,
    restore_bundle: bool = False,
) -> dict[str, Any]:
    """Full 13-step cloud execution lifecycle with durable persistence & failure propagation."""
    phase: str | None = None
    run_id = generate_run_id("invalid", context)
    try:
        # 1. Validate requested phase
        phase = validate_phase(event)
        run_id = generate_run_id(phase, context)
    except Exception as exc:
        return _response(ok=False, status="CONFIGURATION_MISMATCH", run_id=run_id, phase=phase, error_message=str(exc))

    active_store = store if store is not None else _default_store()
    target_db = Path(db_path) if db_path is not None else DB_PATH
    exec_fn = phase_executor or run_phase
    recon_fn = reconciler or phase_reconcile
    lock_acquired = False
    prior_etag: str | None = None
    persisted: dict[str, Any] | None = None

    try:
        with tempfile.TemporaryDirectory(prefix="ea_v9_") as tmp_dir:
            tmp_path = Path(tmp_dir)
            # 2. Restore runtime bundle (when enabled on S3 store)
            if active_store is not None and restore_bundle:
                active_store.restore_runtime_bundle(tmp_path / "bundle")

            # 3. Restore most recent verified account snapshot
            if active_store is not None:
                prior_etag, meta = active_store.restore_latest_snapshot(
                    target_db,
                    expected_account_id=ACCOUNT_ID,
                    expected_activation_utc=expected_activation_utc,
                )
                # 4. Verify account ID and activation timestamp
                restored_activation = (meta.get("account") or {}).get("activation_utc")
                _verify_account_identity(target_db, expected_activation_utc=expected_activation_utc or restored_activation)
            elif target_db.exists():
                _verify_account_identity(target_db, expected_activation_utc=expected_activation_utc)

            # 5. Acquire single-writer lock
            if active_store is not None:
                active_store.acquire_lock(run_id)
                lock_acquired = True

            # 6. Execute requested paper phase
            exec_fn(phase)

            # 7. Reconcile account
            recon = recon_fn() if target_db.exists() else {"status": "UNINITIALIZED", "reconciled": False}
            recon_status = str((recon or {}).get("status", "UNKNOWN"))
            if recon_status == "RECONCILIATION_FAILED":
                return _response(
                    ok=False,
                    status="RECONCILIATION_FAILED",
                    run_id=run_id,
                    phase=phase,
                    snap=account_snapshot() if target_db.exists() else {},
                    error_message="Account reconciliation failed after phase execution",
                )

            # 8-11. Consistent backup, versioned upload, conditional pointer update, verify
            if active_store is not None and target_db.exists():
                persisted = active_store.persist_verified_snapshot(
                    target_db,
                    run_id=run_id,
                    prior_pointer_etag=prior_etag,
                    staging_dir=tmp_path,
                )

            snap = account_snapshot() if target_db.exists() else {}
            final_status = str(snap.get("status", "UNKNOWN"))
            price_status = str((snap.get("health") or {}).get("price_status", ""))
            if final_status in FAILURE_STATUSES or price_status == "DATA_BLOCKED":
                err_status = final_status if final_status in FAILURE_STATUSES else "DATA_BLOCKED"
                return _response(
                    ok=False,
                    status=err_status,
                    run_id=run_id,
                    phase=phase,
                    snap=snap,
                    persisted=persisted,
                    error_message=f"Phase completed with blocking status {err_status}",
                )

            # 13. Return structured result
            return _response(
                ok=True,
                status=final_status,
                run_id=run_id,
                phase=phase,
                snap=snap,
                persisted=persisted,
            )

    except (MissingSnapshotError, StaleSnapshotError) as exc:
        return _response(ok=False, status="STALE_SNAPSHOT", run_id=run_id, phase=phase, error_message=str(exc))
    except (ConditionalWriteConflictError, WriterLockHeldError, PersistenceError) as exc:
        return _response(ok=False, status="PERSISTENCE_FAILED", run_id=run_id, phase=phase, error_message=str(exc))
    except ValueError as exc:
        msg = str(exc)
        st = "CONFIGURATION_MISMATCH" if "CONFIGURATION_MISMATCH" in msg else "EXECUTION_REPAIR_REQUIRED"
        return _response(ok=False, status=st, run_id=run_id, phase=phase, error_message=msg)
    except Exception as exc:
        return _response(ok=False, status="EXECUTION_REPAIR_REQUIRED", run_id=run_id, phase=phase, error_message=str(exc))
    finally:
        # 12. Always release writer lock
        if active_store is not None and lock_acquired:
            try:
                active_store.release_lock(run_id)
            except Exception:
                pass
