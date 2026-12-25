"""Versioned paper decisions and blocked-order replacement."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from zoneinfo import ZoneInfo

from src.event_alpha_final.config import ACCOUNT_ID
from src.event_alpha_final.execution import utc_now_iso

ENGINE_VERSION = "1.0.2"
ET = ZoneInfo("America/New_York")

REVISION_SCHEMA = """
CREATE TABLE IF NOT EXISTS decision_revisions (
    decision_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    decision_session TEXT NOT NULL,
    execution_session TEXT NOT NULL,
    revision INTEGER NOT NULL,
    supersedes_decision_id TEXT,
    input_hash TEXT NOT NULL,
    target_hash TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    status TEXT NOT NULL,
    created_utc TEXT NOT NULL,
    reason TEXT NOT NULL,
    UNIQUE(account_id, decision_session, execution_session, revision)
);

CREATE UNIQUE INDEX IF NOT EXISTS
one_active_decision_per_execution
ON decision_revisions(account_id, execution_session)
WHERE status = 'ACTIVE';
"""


def stable_hash(payload):
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def target_fingerprint(targets):
    normalized = {}
    for ticker, value in sorted(targets.items()):
        weight = float(value)
        if not math.isfinite(weight):
            raise ValueError("Invalid target")
        normalized[ticker] = format(weight, ".15g")
    return stable_hash(normalized)


def revised_decision_id(account_id, decision_session, execution_session, config_hash, input_hash, targets, revision):
    return stable_hash(
        {
            "type": "decision",
            "account": account_id,
            "decision_session": decision_session,
            "execution_session": execution_session,
            "config_hash": config_hash,
            "input_hash": input_hash,
            "target_hash": target_fingerprint(targets),
            "engine_version": ENGINE_VERSION,
            "revision": int(revision),
        }
    )


def revised_order_id(decision_id, ticker, execution_session):
    return stable_hash(
        {
            "type": "order",
            "decision_id": decision_id,
            "ticker": ticker,
            "execution_session": execution_session,
        }
    )


def migrate_revisions(conn):
    conn.executescript(REVISION_SCHEMA)
    existing = conn.execute("SELECT COUNT(*) FROM decision_revisions").fetchone()[0]
    if existing:
        return
    for row in conn.execute("SELECT * FROM decisions").fetchall():
        orders = conn.execute("SELECT status FROM orders WHERE decision_id=?", (row["decision_id"],)).fetchall()
        statuses = {item["status"] for item in orders}
        status = "BLOCKED" if statuses and statuses <= {"BLOCKED_AUDIT", "REJECTED_LATE"} else "ACTIVE"
        if any(item["status"] == "FILLED" for item in orders):
            status = "SETTLED"
        targets = json.loads(row["target_json"])
        conn.execute(
            """INSERT OR IGNORE INTO decision_revisions(
                decision_id, account_id, decision_session, execution_session, revision,
                supersedes_decision_id, input_hash, target_hash, engine_version, status, created_utc, reason
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                row["decision_id"],
                ACCOUNT_ID,
                row["decision_session"],
                row["execution_session"],
                1,
                None,
                row["input_hash"],
                target_fingerprint(targets) if targets else stable_hash({}),
                "1.0.1",
                status,
                row["generated_utc"],
                "migrated_existing_decision",
            ),
        )


def execution_cutoff_passed(execution_session, now=None):
    if now is None:
        current = datetime.now(tz=ET)
    elif hasattr(now, "to_pydatetime"):
        current = now.to_pydatetime()
        if current.tzinfo is None:
            current = current.replace(tzinfo=ET)
        else:
            current = current.astimezone(ET)
    else:
        current = now.astimezone(ET)
    open_ts = datetime.fromisoformat(f"{execution_session}T09:30:00").replace(tzinfo=ET)
    return current >= open_ts


def persist_versioned_decision(
    conn,
    *,
    decision_session,
    execution_session,
    config_hash,
    input_hash,
    targets,
    diagnostics,
    reason,
    now=None,
    created_utc=None,
):
    migrate_revisions(conn)
    if execution_cutoff_passed(execution_session, now=now):
        raise RuntimeError("Execution cutoff has passed")
    target_hash = target_fingerprint(targets)
    active = conn.execute(
        "SELECT * FROM decision_revisions WHERE account_id=? AND execution_session=? AND status='ACTIVE'",
        (ACCOUNT_ID, execution_session),
    ).fetchone()
    if active and active["input_hash"] == input_hash and active["target_hash"] == target_hash:
        orders = [dict(r) for r in conn.execute("SELECT * FROM orders WHERE decision_id=?", (active["decision_id"],)).fetchall()]
        return {"decision_id": active["decision_id"], "revision": active["revision"], "orders": orders, "idempotent": True}
    if active:
        filled = conn.execute(
            "SELECT COUNT(*) FROM fills WHERE order_id IN (SELECT order_id FROM orders WHERE decision_id=?)",
            (active["decision_id"],),
        ).fetchone()[0]
        if filled:
            raise RuntimeError("Cannot supersede a settled decision")
        conn.execute("UPDATE decision_revisions SET status='SUPERSEDED' WHERE decision_id=?", (active["decision_id"],))
        conn.execute("UPDATE orders SET status='SUPERSEDED' WHERE decision_id=? AND status='PENDING'", (active["decision_id"],))
    prior = conn.execute(
        "SELECT * FROM decision_revisions WHERE account_id=? AND execution_session=? ORDER BY revision DESC LIMIT 1",
        (ACCOUNT_ID, execution_session),
    ).fetchone()
    revision = 1 if prior is None else int(prior["revision"]) + 1
    supersedes = None if prior is None else prior["decision_id"]
    if prior and prior["status"] == "SETTLED":
        raise RuntimeError("Cannot supersede a settled decision")
    decision_id = revised_decision_id(ACCOUNT_ID, decision_session, execution_session, config_hash, input_hash, targets, revision)
    created = created_utc or utc_now_iso()
    conn.execute(
        """INSERT INTO decision_revisions(
            decision_id, account_id, decision_session, execution_session, revision,
            supersedes_decision_id, input_hash, target_hash, engine_version, status, created_utc, reason
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (decision_id, ACCOUNT_ID, decision_session, execution_session, revision, supersedes, input_hash, target_hash, ENGINE_VERSION, "ACTIVE", created, reason),
    )
    conn.execute(
        """INSERT INTO decisions(decision_id, decision_session, execution_session, generated_utc, config_hash, input_hash, target_json, diagnostics_json)
           VALUES (?,?,?,?,?,?,?,?)""",
        (decision_id, decision_session, execution_session, created, config_hash, input_hash, json.dumps(targets, sort_keys=True), json.dumps(diagnostics, default=str)),
    )
    inserted = 0
    for ticker, weight in targets.items():
        order_id = revised_order_id(decision_id, ticker, execution_session)
        existing_fill = conn.execute("SELECT fill_id FROM fills WHERE order_id=?", (order_id,)).fetchone()
        if existing_fill:
            raise RuntimeError("Never replace an order with an existing fill")
        sleeve = "ETF" if ticker in {"TLT", "IEF", "GLD", "DBC", "UUP"} else "EQUITY"
        conn.execute(
            """INSERT INTO orders(order_id, decision_id, ticker, sleeve, side, target_weight, execution_session, status, created_utc, reason)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (order_id, decision_id, ticker, sleeve, "TARGET" if float(weight) > 1e-12 else "EXIT", float(weight), execution_session, "PENDING", created, reason),
        )
        inserted += 1
    if inserted != len(targets):
        raise RuntimeError("Order insertion count mismatch")
    orders = [dict(r) for r in conn.execute("SELECT * FROM orders WHERE decision_id=?", (decision_id,)).fetchall()]
    if len(orders) != len(targets):
        raise RuntimeError("Persisted order count mismatch")
    return {"decision_id": decision_id, "revision": revision, "orders": orders, "idempotent": False, "supersedes": supersedes}
