"""S3 persistence helpers for a single-writer paper database. Not invoked in this task."""

from __future__ import annotations

import hashlib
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
