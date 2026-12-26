"""Idempotent SQLite ledger for the V9_0 forward paper account."""

from __future__ import annotations

import fcntl
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS account (
    account_id TEXT PRIMARY KEY,
    strategy_version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    activation_utc TEXT NOT NULL,
    initial_capital REAL NOT NULL,
    cash REAL NOT NULL,
    last_settled_session TEXT,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS positions (
    account_id TEXT NOT NULL,
    ticker TEXT NOT NULL,
    sleeve TEXT NOT NULL,
    shares REAL NOT NULL,
    cost_basis REAL NOT NULL,
    last_mark REAL,
    updated_utc TEXT NOT NULL,
    PRIMARY KEY (account_id, ticker, sleeve)
);

CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    ticker TEXT NOT NULL,
    sleeve TEXT NOT NULL,
    signal_session TEXT NOT NULL,
    known_at TEXT NOT NULL,
    eligible_session TEXT NOT NULL,
    entry_session TEXT,
    expiry_session TEXT,
    score REAL,
    status TEXT NOT NULL,
    rejection_reason TEXT,
    source_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS decisions (
    decision_id TEXT PRIMARY KEY,
    decision_session TEXT NOT NULL,
    execution_session TEXT NOT NULL,
    generated_utc TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    target_json TEXT NOT NULL,
    diagnostics_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    decision_id TEXT NOT NULL,
    ticker TEXT NOT NULL,
    sleeve TEXT NOT NULL,
    side TEXT NOT NULL,
    target_weight REAL,
    execution_session TEXT NOT NULL,
    status TEXT NOT NULL,
    created_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fills (
    fill_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    ticker TEXT NOT NULL,
    execution_session TEXT NOT NULL,
    shares REAL NOT NULL,
    price REAL NOT NULL,
    notional REAL NOT NULL,
    fee REAL NOT NULL,
    recorded_utc TEXT NOT NULL,
    UNIQUE(order_id)
);

CREATE TABLE IF NOT EXISTS daily_nav (
    session TEXT PRIMARY KEY,
    opening_nav REAL NOT NULL,
    closing_nav REAL NOT NULL,
    cash REAL NOT NULL,
    equity_value REAL NOT NULL,
    etf_value REAL NOT NULL,
    interest REAL NOT NULL,
    fees REAL NOT NULL,
    realized_pnl REAL NOT NULL,
    unrealized_pnl REAL NOT NULL,
    net_return REAL NOT NULL,
    drawdown REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS run_log (
    run_id TEXT PRIMARY KEY,
    started_utc TEXT NOT NULL,
    finished_utc TEXT,
    session TEXT,
    status TEXT NOT NULL,
    error_message TEXT,
    input_hash TEXT
);

CREATE TABLE IF NOT EXISTS data_health (
    session TEXT NOT NULL,
    source TEXT NOT NULL,
    observed_at TEXT,
    status TEXT NOT NULL,
    details TEXT,
    PRIMARY KEY(session, source)
);

CREATE TABLE IF NOT EXISTS lots (
    lot_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    ticker TEXT NOT NULL,
    sleeve TEXT NOT NULL,
    shares REAL NOT NULL,
    entry_session TEXT,
    expiry_session TEXT,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cash_movements (
    movement_id TEXT PRIMARY KEY,
    session TEXT NOT NULL,
    kind TEXT NOT NULL,
    amount REAL NOT NULL,
    recorded_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id TEXT PRIMARY KEY,
    session TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    path TEXT NOT NULL,
    recorded_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS revisions (
    revision_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    key TEXT NOT NULL,
    observed_utc TEXT NOT NULL,
    details TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit (
    audit_id TEXT PRIMARY KEY,
    recorded_utc TEXT NOT NULL,
    kind TEXT NOT NULL,
    details TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS risk_state (
    session TEXT PRIMARY KEY,
    gross_exposure REAL NOT NULL,
    cash REAL NOT NULL,
    drawdown REAL NOT NULL,
    alerts_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cash_intervals (
    interval_id TEXT PRIMARY KEY,
    start_session TEXT NOT NULL,
    end_session TEXT NOT NULL,
    opening_cash REAL NOT NULL,
    known_annual_rate REAL NOT NULL,
    rate_known_at TEXT NOT NULL,
    interest REAL NOT NULL,
    recorded_utc TEXT NOT NULL,
    UNIQUE(start_session, end_session)
);

CREATE TABLE IF NOT EXISTS execution_adjustments (
    adjustment_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    original_target_weight REAL NOT NULL,
    executable_target_weight REAL NOT NULL,
    observed_utc TEXT NOT NULL,
    calculated_utc TEXT NOT NULL,
    execution_eligible_after_utc TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_utc TEXT NOT NULL,
    UNIQUE(order_id, input_hash)
);
"""


def migrate(connection):
    cols = {row[1] for row in connection.execute("PRAGMA table_info(positions)").fetchall()}
    if "average_cost" not in cols:
        connection.execute("ALTER TABLE positions ADD COLUMN average_cost REAL")
    fill_cols = {row[1] for row in connection.execute("PRAGMA table_info(fills)").fetchall()}
    if "reason" not in fill_cols:
        connection.execute("ALTER TABLE fills ADD COLUMN reason TEXT")
    order_cols = {row[1] for row in connection.execute("PRAGMA table_info(orders)").fetchall()}
    if "reason" not in order_cols:
        connection.execute("ALTER TABLE orders ADD COLUMN reason TEXT")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS cash_intervals (
            interval_id TEXT PRIMARY KEY,
            start_session TEXT NOT NULL,
            end_session TEXT NOT NULL,
            opening_cash REAL NOT NULL,
            known_annual_rate REAL NOT NULL,
            rate_known_at TEXT NOT NULL,
            interest REAL NOT NULL,
            recorded_utc TEXT NOT NULL,
            UNIQUE(start_session, end_session)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS execution_adjustments (
            adjustment_id TEXT PRIMARY KEY,
            order_id TEXT NOT NULL,
            decision_id TEXT NOT NULL,
            original_target_weight REAL NOT NULL,
            executable_target_weight REAL NOT NULL,
            observed_utc TEXT NOT NULL,
            calculated_utc TEXT NOT NULL,
            execution_eligible_after_utc TEXT NOT NULL,
            input_hash TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_utc TEXT NOT NULL,
            UNIQUE(order_id, input_hash)
        )
        """
    )


def record_execution_adjustment(
    connection,
    *,
    order_id: str,
    decision_id: str,
    original_target_weight: float,
    executable_target_weight: float,
    observed_utc: str,
    calculated_utc: str,
    execution_eligible_after_utc: str,
    input_hash: str,
    reason: str,
    created_utc: str,
) -> tuple[str, bool]:
    """Append an immutable execution adjustment record without mutating the order row.

    Returns (adjustment_id, inserted_flag). Blocked and filled orders cannot receive adjustments.
    """
    row = connection.execute("SELECT status FROM orders WHERE order_id=?", (order_id,)).fetchone()
    if row is None:
        raise ValueError(f"Unknown order_id: {order_id}")
    if row["status"] in {"BLOCKED_AUDIT", "FILLED", "REJECTED_LATE"}:
        raise ValueError(f"Refusing to adjust immutable order with status={row['status']}")
    adjustment_id = deterministic_id("exec_adj", order_id, input_hash)
    cur = connection.execute(
        """INSERT OR IGNORE INTO execution_adjustments(
            adjustment_id, order_id, decision_id, original_target_weight,
            executable_target_weight, observed_utc, calculated_utc,
            execution_eligible_after_utc, input_hash, reason, created_utc
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (
            adjustment_id,
            order_id,
            decision_id,
            float(original_target_weight),
            float(executable_target_weight),
            str(observed_utc),
            str(calculated_utc),
            str(execution_eligible_after_utc),
            str(input_hash),
            str(reason),
            str(created_utc),
        ),
    )
    return adjustment_id, cur.rowcount > 0


def deterministic_id(*parts):
    encoded = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def connect_database(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = FULL")
    connection.executescript(SCHEMA)
    migrate(connection)
    from src.event_alpha_final.decisions import migrate_revisions
    migrate_revisions(connection)
    return connection


@contextmanager
def process_lock(path: Path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        handle.close()
        raise RuntimeError("Concurrent run prevented") from exc
    try:
        yield handle
    finally:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def backup_database(src: Path, dest: Path) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(src)
    target = sqlite3.connect(dest)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return dest
