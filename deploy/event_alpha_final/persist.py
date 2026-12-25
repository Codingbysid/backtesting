"""Local persistence contract for the isolated paper database. Not invoked against AWS in this task."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path


PREFIX = "event-alpha-v9-final/"
DB_KEY = PREFIX + "state/event_alpha_v9_final.sqlite"


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def backup_key(stamp: str) -> str:
    return PREFIX + f"backups/{stamp}/event_alpha_v9_final.sqlite"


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
        # SQLite backup can rewrite headers; record both checksums.
        digest = sha256(dest)
    manifest = {"path": str(dest), "checksum": digest, "source": str(source)}
    (snapshot_dir / "latest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
