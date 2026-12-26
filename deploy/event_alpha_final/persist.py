"""Durable S3 + local persistence contract for isolated Event Alpha V9.0 paper state."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PREFIX = "event-alpha-v9-final/"
DB_KEY = PREFIX + "state/event_alpha_v9_final.sqlite"
POINTER_KEY = PREFIX + "state/current.json"
LOCK_KEY = PREFIX + "locks/writer.lock"
BUNDLE_KEY = PREFIX + "bundles/release_bundle_v104.tar.xz"
BUNDLE_MANIFEST_KEY = PREFIX + "bundles/release_bundle_v104.manifest.json"


class PersistenceError(RuntimeError):
    """Base error for persistence failures."""


class MissingSnapshotError(PersistenceError):
    """Raised when no verified remote snapshot exists."""


class StaleSnapshotError(PersistenceError):
    """Raised when a remote snapshot fails checksum, integrity, or identity checks."""


class ConditionalWriteConflictError(PersistenceError):
    """Raised when a conditional S3 pointer write conflicts with a concurrent writer."""


class WriterLockHeldError(PersistenceError):
    """Raised when another active writer already holds the single-writer lock."""


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def backup_key(stamp: str) -> str:
    return PREFIX + f"backups/{stamp}/event_alpha_v9_final.sqlite"


def snapshot_key(run_id: str, digest: str) -> str:
    return PREFIX + f"snapshots/{run_id}_{digest[:16]}.sqlite"


def assert_isolated(key: str) -> None:
    if "paper_trading.db" in key or key.startswith("state/data/"):
        raise ValueError("Refusing to reuse the CCFA database key")
    if not key.startswith(PREFIX):
        raise ValueError("Key is outside the Event Alpha prefix")


def restore_latest(snapshot_dir: Path, destination: Path) -> Path:
    snapshot_dir = Path(snapshot_dir)
    candidates = sorted(snapshot_dir.glob("*.sqlite"))
    if not candidates:
        raise FileNotFoundError("No recoverable snapshot")
    source = candidates[-1]
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True) as original:
        with sqlite3.connect(destination) as restored:
            original.backup(restored)
            if restored.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Restored snapshot failed integrity check")
    return destination


def upload_snapshot(source: Path, snapshot_dir: Path, expected_checksum: str | None = None) -> dict:
    source = Path(source)
    digest = sha256(source)
    if expected_checksum and digest != expected_checksum:
        raise RuntimeError("Stale concurrent write rejected")
    snapshot_dir = Path(snapshot_dir)
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    dest = snapshot_dir / f"{digest[:16]}.sqlite"
    with sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True) as original:
        with sqlite3.connect(dest) as backup:
            original.backup(backup)
    if sha256(dest) != digest:
        digest = sha256(dest)
    manifest = {"path": str(dest), "checksum": digest, "source": str(source)}
    (snapshot_dir / "latest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def _is_not_found(exc: Exception) -> bool:
    code = ""
    resp = getattr(exc, "response", None)
    if isinstance(resp, dict):
        code = str(resp.get("Error", {}).get("Code", ""))
    return code in {"NoSuchKey", "404", "NotFound"} or isinstance(exc, FileNotFoundError)


def _is_precondition_failed(exc: Exception) -> bool:
    code = ""
    resp = getattr(exc, "response", None)
    if isinstance(resp, dict):
        code = str(resp.get("Error", {}).get("Code", ""))
    return code in {"PreconditionFailed", "412", "ConditionalRequestConflict"}


def _verify_sqlite_file(path: Path, expected_account_id: str | None = None, expected_activation_utc: str | None = None) -> dict[str, Any]:
    with sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True) as conn:
        check = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            raise StaleSnapshotError(f"SQLite integrity check failed: {check}")
        row = conn.execute("SELECT account_id, activation_utc, config_hash, status, cash FROM account LIMIT 1").fetchone()
        if row is None:
            raise StaleSnapshotError("Snapshot contains no account row")
        acct_id, activation_utc, cfg_hash, status, cash = row
        if expected_account_id and str(acct_id) != str(expected_account_id):
            raise StaleSnapshotError(f"Account ID mismatch: {acct_id} != {expected_account_id}")
        if expected_activation_utc and str(activation_utc) != str(expected_activation_utc):
            raise StaleSnapshotError(f"Activation mismatch: {activation_utc} != {expected_activation_utc}")
        return {
            "account_id": str(acct_id),
            "activation_utc": str(activation_utc),
            "config_hash": str(cfg_hash),
            "status": str(status),
            "cash": float(cash),
        }


class S3StateStore:
    """S3-backed versioned snapshot store with conditional pointer updates and writer lock."""

    def __init__(self, client: Any, bucket: str, prefix: str = PREFIX) -> None:
        if not prefix.startswith(PREFIX) and prefix != PREFIX:
            raise ValueError("S3 prefix must remain isolated under event-alpha-v9-final/")
        self.client = client
        self.bucket = bucket
        self.prefix = prefix if prefix.endswith("/") else prefix + "/"
        self.pointer_key = self.prefix + "state/current.json"
        self.lock_key = self.prefix + "locks/writer.lock"
        self.bundle_key = self.prefix + "bundles/release_bundle_v104.tar.xz"
        self.bundle_manifest_key = self.prefix + "bundles/release_bundle_v104.manifest.json"

    def _read_bytes(self, key: str) -> tuple[bytes, str]:
        assert_isolated(key)
        resp = self.client.get_object(Bucket=self.bucket, Key=key)
        body = resp["Body"]
        data = body.read() if hasattr(body, "read") else bytes(body)
        etag = str(resp.get("ETag", "")).strip('"')
        return data, etag

    def acquire_lock(self, run_id: str) -> str:
        assert_isolated(self.lock_key)
        payload = json.dumps({
            "run_id": run_id,
            "acquired_utc": datetime.now(timezone.utc).isoformat(),
        }).encode("utf-8")
        try:
            resp = self.client.put_object(
                Bucket=self.bucket,
                Key=self.lock_key,
                Body=payload,
                ContentType="application/json",
                IfNoneMatch="*",
            )
            return str(resp.get("ETag", "")).strip('"')
        except Exception as exc:
            if _is_precondition_failed(exc):
                raise WriterLockHeldError(f"Single-writer lock already held at {self.lock_key}") from exc
            raise PersistenceError(f"Failed to acquire writer lock: {exc}") from exc

    def release_lock(self, run_id: str) -> None:
        assert_isolated(self.lock_key)
        try:
            data, _ = self._read_bytes(self.lock_key)
            meta = json.loads(data.decode("utf-8"))
            if meta.get("run_id") == run_id:
                self.client.delete_object(Bucket=self.bucket, Key=self.lock_key)
        except Exception as exc:
            if not _is_not_found(exc):
                raise

    def restore_runtime_bundle(self, dest_dir: Path, expected_sha256: str | None = None) -> dict[str, Any]:
        dest_dir = Path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        manifest_bytes, _ = self._read_bytes(self.bundle_manifest_key)
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        bundle_bytes, _ = self._read_bytes(self.bundle_key)
        actual_sha = sha256_bytes(bundle_bytes)
        want_sha = expected_sha256 or manifest.get("bundle_sha256")
        if want_sha and actual_sha != want_sha:
            raise StaleSnapshotError(f"Runtime bundle checksum mismatch: {actual_sha} != {want_sha}")
        archive = dest_dir / "release_bundle_v104.tar.xz"
        archive.write_bytes(bundle_bytes)
        with tarfile.open(archive, mode="r:xz") as tf:
            tf.extractall(dest_dir, filter="data")
        return {"bundle_sha256": actual_sha, "manifest": manifest}

    def restore_latest_snapshot(
        self,
        destination: Path,
        expected_account_id: str,
        expected_activation_utc: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        try:
            pointer_bytes, pointer_etag = self._read_bytes(self.pointer_key)
        except Exception as exc:
            if _is_not_found(exc):
                raise MissingSnapshotError(f"No remote snapshot pointer at {self.pointer_key}") from exc
            raise PersistenceError(f"Failed reading snapshot pointer: {exc}") from exc

        pointer = json.loads(pointer_bytes.decode("utf-8"))
        snap_key = str(pointer.get("snapshot_key", ""))
        expected_sha = str(pointer.get("sha256", ""))
        assert_isolated(snap_key)
        if not snap_key or not expected_sha:
            raise StaleSnapshotError("Invalid snapshot pointer metadata")

        snap_bytes, _ = self._read_bytes(snap_key)
        actual_sha = sha256_bytes(snap_bytes)
        if actual_sha != expected_sha:
            raise StaleSnapshotError(f"Snapshot SHA-256 mismatch: {actual_sha} != {expected_sha}")

        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = destination.with_suffix(".restoring")
        tmp_path.write_bytes(snap_bytes)
        acct_info = _verify_sqlite_file(tmp_path, expected_account_id, expected_activation_utc)
        # Restore cleanly via SQLite backup API into destination
        if destination.exists():
            destination.unlink()
        with sqlite3.connect(f"file:{tmp_path.resolve()}?mode=ro", uri=True) as src_conn:
            with sqlite3.connect(destination) as dst_conn:
                src_conn.backup(dst_conn)
        tmp_path.unlink(missing_ok=True)
        return pointer_etag, {**pointer, "account": acct_info}

    def persist_verified_snapshot(
        self,
        source_db: Path,
        run_id: str,
        prior_pointer_etag: str | None,
        staging_dir: Path | None = None,
    ) -> dict[str, Any]:
        source_db = Path(source_db)
        if not source_db.is_file():
            raise PersistenceError(f"Source DB missing: {source_db}")
        stage = Path(staging_dir) if staging_dir else source_db.parent
        stage.mkdir(parents=True, exist_ok=True)
        backup_file = stage / f"{run_id}_backup.sqlite"
        with sqlite3.connect(f"file:{source_db.resolve()}?mode=ro", uri=True) as orig:
            with sqlite3.connect(backup_file) as bk:
                orig.backup(bk)
        acct_info = _verify_sqlite_file(backup_file)
        data = backup_file.read_bytes()
        digest = sha256_bytes(data)
        key = self.prefix + f"snapshots/{run_id}_{digest[:16]}.sqlite"
        assert_isolated(key)

        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType="application/x-sqlite3",
            Metadata={"sha256": digest, "run_id": run_id, "account_id": acct_info["account_id"]},
        )

        # Verify uploaded snapshot before advancing pointer
        verify_bytes, _ = self._read_bytes(key)
        if sha256_bytes(verify_bytes) != digest:
            raise PersistenceError("Uploaded snapshot verification checksum mismatch")

        pointer = {
            "snapshot_key": key,
            "sha256": digest,
            "run_id": run_id,
            "account_id": acct_info["account_id"],
            "activation_utc": acct_info["activation_utc"],
            "config_hash": acct_info["config_hash"],
            "status": acct_info["status"],
            "cash": acct_info["cash"],
            "updated_utc": datetime.now(timezone.utc).isoformat(),
        }
        pointer_bytes = json.dumps(pointer, sort_keys=True, indent=2).encode("utf-8")
        put_kwargs: dict[str, Any] = {
            "Bucket": self.bucket,
            "Key": self.pointer_key,
            "Body": pointer_bytes,
            "ContentType": "application/json",
        }
        if prior_pointer_etag:
            put_kwargs["IfMatch"] = f'"{prior_pointer_etag.strip(chr(34))}"'
        else:
            put_kwargs["IfNoneMatch"] = "*"

        try:
            resp = self.client.put_object(**put_kwargs)
            new_etag = str(resp.get("ETag", "")).strip('"')
        except Exception as exc:
            if _is_precondition_failed(exc):
                raise ConditionalWriteConflictError(
                    f"Conditional write conflict updating {self.pointer_key} (prior_etag={prior_pointer_etag})"
                ) from exc
            raise PersistenceError(f"Failed updating snapshot pointer: {exc}") from exc

        # Re-read pointer to confirm persisted state
        confirm_bytes, _ = self._read_bytes(self.pointer_key)
        confirm = json.loads(confirm_bytes.decode("utf-8"))
        if confirm.get("sha256") != digest or confirm.get("snapshot_key") != key:
            raise PersistenceError("Pointer confirmation mismatch after upload")

        backup_file.unlink(missing_ok=True)
        return {"pointer": pointer, "etag": new_etag, "snapshot_key": key, "sha256": digest}


def seed_initial_snapshot(store: S3StateStore, source_db: Path, run_id: str = "seed") -> dict[str, Any]:
    """Seed an initial remote snapshot ONLY if none exists. Never overwrites existing account."""
    try:
        store._read_bytes(store.pointer_key)
        raise ConditionalWriteConflictError(
            f"Refusing to overwrite existing remote paper account at {store.pointer_key}"
        )
    except Exception as exc:
        if isinstance(exc, ConditionalWriteConflictError):
            raise
        if not _is_not_found(exc):
            raise
    return store.persist_verified_snapshot(source_db, run_id=run_id, prior_pointer_etag=None)
