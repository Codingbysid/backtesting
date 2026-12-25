"""Immutable V12.4 diagnostic review storage."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews (
    evidence_id TEXT PRIMARY KEY,
    queue_hash TEXT NOT NULL,
    document_sha256 TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (status IN ('DRAFT', 'LOCKED', 'UNCERTAIN'))
);
CREATE TABLE IF NOT EXISTS review_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    evidence_id TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    queue_hash TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS prevent_locked_update
BEFORE UPDATE ON reviews
WHEN OLD.status = 'LOCKED'
BEGIN
    SELECT RAISE(ABORT, 'Locked review is immutable');
END;
CREATE TRIGGER IF NOT EXISTS prevent_locked_delete
BEFORE DELETE ON reviews
WHEN OLD.status = 'LOCKED'
BEGIN
    SELECT RAISE(ABORT, 'Locked review is immutable');
END;
CREATE TABLE IF NOT EXISTS review_amendments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    evidence_id TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    payload TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS prevent_amendment_update
BEFORE UPDATE ON review_amendments
BEGIN
    SELECT RAISE(ABORT, 'Amendments are append-only');
END;
CREATE TRIGGER IF NOT EXISTS prevent_amendment_delete
BEFORE DELETE ON review_amendments
BEGIN
    SELECT RAISE(ABORT, 'Amendments are append-only');
END;
"""


def connect(path):
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    return conn


def valid_reviewer(value):
    value = str(value or "").strip()
    if value.lower() in {"", "none", "null", "nan", "unknown"}:
        raise ValueError("Reviewer identifier required")
    return value


def _decimal(value):
    if value is None or str(value).strip() == "":
        return None
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        raise ValueError("Invalid numerical input")
    if not number.is_finite():
        raise ValueError("Invalid numerical input")
    return number


def validate_payload(payload, status):
    classification = str(payload.get("classification") or "")
    allowed = {
        "ANNUAL_REVENUE", "ANNUAL_EPS", "BOTH", "QUARTERLY_ONLY",
        "HISTORICAL", "WITHDRAWAL", "INSUFFICIENT",
    }
    if status != "DRAFT" and classification not in allowed:
        raise ValueError("Classification required")
    if classification and classification not in allowed and status == "DRAFT":
        raise ValueError("Invalid classification")
    for prefix in ("revenue", "eps"):
        low = _decimal(payload.get(f"{prefix}_low"))
        high = _decimal(payload.get(f"{prefix}_high"))
        point = _decimal(payload.get(f"{prefix}_point"))
        if low is not None and high is not None and low > high:
            raise ValueError("Reversed range")
        if prefix == "revenue" and any(v is not None and v < 0 for v in (low, high, point)):
            raise ValueError("Negative revenue is invalid")
    unknown_tokens = {"", "UNKNOWN", "UNSPECIFIED"}
    if status == "LOCKED" and classification in {"ANNUAL_REVENUE", "BOTH"}:
        if str(payload.get("revenue_unknown") or "") != "YES":
            specified = any(str(payload.get(key) or "").strip() for key in ("revenue_low", "revenue_high", "revenue_point"))
            currency = str(payload.get("revenue_currency") or "").strip().upper()
            unit = str(payload.get("revenue_unit") or "").strip().upper()
            if specified and (currency in unknown_tokens or unit in unknown_tokens):
                raise ValueError("Currency and units required")
    if status == "LOCKED" and classification in {"ANNUAL_EPS", "BOTH"}:
        if str(payload.get("eps_unknown") or "") != "YES":
            specified = any(str(payload.get(key) or "").strip() for key in ("eps_low", "eps_high", "eps_point"))
            currency = str(payload.get("eps_currency") or "").strip().upper()
            if specified and currency in unknown_tokens:
                raise ValueError("Currency required")
    return payload


def save_review(conn, item, reviewer, payload, status):
    reviewer = valid_reviewer(reviewer)
    if status not in {"DRAFT", "LOCKED", "UNCERTAIN"}:
        raise ValueError("Invalid review status")
    validate_payload(payload, status)
    now = datetime.now(timezone.utc).isoformat()
    encoded = json.dumps(payload, sort_keys=True, allow_nan=False)
    conn.execute("BEGIN IMMEDIATE")
    try:
        previous = conn.execute(
            "SELECT status, reviewer, queue_hash, document_sha256, payload FROM reviews WHERE evidence_id = ?",
            (item["evidence_id"],),
        ).fetchone()
        if previous:
            if previous["status"] == "LOCKED":
                if (
                    previous["payload"] == encoded
                    and previous["reviewer"] == reviewer
                    and previous["queue_hash"] == item["queue_hash"]
                    and previous["document_sha256"] == item["document_sha256"]
                    and status == "LOCKED"
                ):
                    conn.commit()
                    return "ALREADY_SAVED"
                raise ValueError("Review already locked")
            if previous["queue_hash"] != item["queue_hash"]:
                raise ValueError("Queue fingerprint mismatch")
            if previous["document_sha256"] != item["document_sha256"]:
                raise ValueError("Document fingerprint mismatch")
            if previous["reviewer"] != reviewer:
                raise ValueError("Reviewer mismatch")
        conn.execute(
            """
            INSERT INTO reviews (evidence_id, queue_hash, document_sha256, reviewer, payload, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(evidence_id) DO UPDATE SET payload = excluded.payload, status = excluded.status, updated_at = excluded.updated_at
            """,
            (item["evidence_id"], item["queue_hash"], item["document_sha256"], reviewer, encoded, status, now, now),
        )
        conn.execute(
            "INSERT INTO review_history (evidence_id, reviewer, queue_hash, payload, status, recorded_at) VALUES (?, ?, ?, ?, ?, ?)",
            (item["evidence_id"], reviewer, item["queue_hash"], encoded, status, now),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return "SAVED"


def save_amendment(conn, evidence_id, reviewer, payload):
    reviewer = valid_reviewer(reviewer)
    now = datetime.now(timezone.utc).isoformat()
    encoded = json.dumps(payload, sort_keys=True, allow_nan=False)
    conn.execute(
        "INSERT INTO review_amendments (evidence_id, reviewer, payload, recorded_at) VALUES (?, ?, ?, ?)",
        (evidence_id, reviewer, encoded, now),
    )
    conn.commit()
    return "AMENDED"


def load_amendments(conn):
    rows = conn.execute(
        "SELECT evidence_id, payload FROM review_amendments ORDER BY id"
    ).fetchall()
    merged = {}
    for row in rows:
        payload = json.loads(row["payload"])
        current = merged.setdefault(row["evidence_id"], {})
        for key, value in payload.items():
            if key not in current or str(current.get(key) or "").strip() == "":
                current[key] = value
    return merged
