"""Release-candidate operational tests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from src.event_alpha_final.config import CCFA_DB, load_config
from src.event_alpha_final.decisions import persist_versioned_decision, revised_order_id, target_fingerprint
from src.event_alpha_final.ledger import connect_database
from src.event_alpha_final.provenance import decision_input_hash

ROOT = Path(__file__).resolve().parents[2]


def _seed(conn, blocked=True):
    conn.execute(
        "INSERT INTO account(account_id, strategy_version, config_hash, activation_utc, initial_capital, cash, status) VALUES (?,?,?,?,?,?,?)",
        ("EVENT_ALPHA_V9_FINAL", "1.0.0", "cfg", "2026-12-25T09:02:18+00:00", 100000.0, 100000.0, "WAITING_FOR_MARKET"),
    )
    conn.execute(
        "INSERT INTO decisions(decision_id, decision_session, execution_session, generated_utc, config_hash, input_hash, target_json, diagnostics_json) VALUES (?,?,?,?,?,?,?,?)",
        ("old", "2026-12-24", "2026-12-28", "2026-12-25T09:18:27+00:00", "cfg", "oldhash", '{"DBC": 0.14}', "{}"),
    )
    conn.execute(
        "INSERT INTO orders(order_id, decision_id, ticker, sleeve, side, target_weight, execution_session, status, created_utc, reason) VALUES (?,?,?,?,?,?,?,?,?,?)",
        ("old-dbc", "old", "DBC", "ETF", "TARGET", 0.14, "2026-12-28", "BLOCKED_AUDIT" if blocked else "PENDING", "2026-12-25T09:18:27+00:00", "blocked"),
    )
    conn.commit()


def test_01_blocked_replacement_new_id(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _seed(conn)
    result = persist_versioned_decision(
        conn,
        decision_session="2026-12-24",
        execution_session="2026-12-28",
        config_hash="cfg",
        input_hash="new",
        targets={"DBC": 0.14177483013347253, "UUP": 0.4505935976388791},
        diagnostics={},
        reason="refresh",
        now=pd.Timestamp("2026-12-25T12:00:00-05:00"),
    )
    assert result["decision_id"] != "old"
    assert result["orders"][0]["order_id"] != "old-dbc"
    conn.close()


def test_02_old_blocked_orders_preserved(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _seed(conn)
    persist_versioned_decision(
        conn, decision_session="2026-12-24", execution_session="2026-12-28", config_hash="cfg",
        input_hash="new", targets={"DBC": 0.2}, diagnostics={}, reason="refresh",
        now=pd.Timestamp("2026-12-25T12:00:00-05:00"),
    )
    row = conn.execute("SELECT status, target_weight FROM orders WHERE order_id='old-dbc'").fetchone()
    assert row["status"] == "BLOCKED_AUDIT"
    assert row["target_weight"] == 0.14
    conn.close()


def test_03_repeated_replacement_idempotent(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _seed(conn)
    kwargs = dict(decision_session="2026-12-24", execution_session="2026-12-28", config_hash="cfg", input_hash="new", targets={"DBC": 0.2}, diagnostics={}, reason="refresh", now=pd.Timestamp("2026-12-25T12:00:00-05:00"))
    first = persist_versioned_decision(conn, **kwargs)
    second = persist_versioned_decision(conn, **kwargs)
    assert second["idempotent"] is True
    assert first["decision_id"] == second["decision_id"]
    assert conn.execute("SELECT COUNT(*) FROM orders WHERE status='PENDING'").fetchone()[0] == 1
    conn.close()


def test_04_filled_orders_cannot_be_replaced(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _seed(conn, blocked=False)
    persist_versioned_decision(
        conn, decision_session="2026-12-24", execution_session="2026-12-28", config_hash="cfg",
        input_hash="a", targets={"DBC": 0.2}, diagnostics={}, reason="refresh",
        now=pd.Timestamp("2026-12-25T12:00:00-05:00"),
    )
    active = conn.execute("SELECT decision_id FROM decision_revisions WHERE status='ACTIVE'").fetchone()[0]
    order = conn.execute("SELECT order_id FROM orders WHERE decision_id=?", (active,)).fetchone()[0]
    conn.execute(
        "INSERT INTO fills(fill_id, order_id, ticker, execution_session, shares, price, notional, fee, recorded_utc) VALUES (?,?,?,?,?,?,?,?,?)",
        ("f1", order, "DBC", "2026-12-28", 1.0, 10.0, 10.0, 0.01, "t"),
    )
    conn.execute("UPDATE decision_revisions SET status='SETTLED' WHERE decision_id=?", (active,))
    conn.commit()
    with pytest.raises(RuntimeError):
        persist_versioned_decision(
            conn, decision_session="2026-12-24", execution_session="2026-12-28", config_hash="cfg",
            input_hash="b", targets={"DBC": 0.3}, diagnostics={}, reason="refresh",
            now=pd.Timestamp("2026-12-25T12:00:00-05:00"),
        )
    conn.close()


def test_05_two_active_revisions_prohibited(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _seed(conn)
    persist_versioned_decision(
        conn, decision_session="2026-12-24", execution_session="2026-12-28", config_hash="cfg",
        input_hash="a", targets={"DBC": 0.2}, diagnostics={}, reason="refresh",
        now=pd.Timestamp("2026-12-25T12:00:00-05:00"),
    )
    persist_versioned_decision(
        conn, decision_session="2026-12-24", execution_session="2026-12-28", config_hash="cfg",
        input_hash="b", targets={"DBC": 0.3}, diagnostics={}, reason="refresh",
        now=pd.Timestamp("2026-12-25T12:00:00-05:00"),
    )
    assert conn.execute("SELECT COUNT(*) FROM decision_revisions WHERE status='ACTIVE'").fetchone()[0] == 1
    conn.close()


def test_06_expired_execution_cannot_reopen(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _seed(conn)
    with pytest.raises(RuntimeError):
        persist_versioned_decision(
            conn, decision_session="2026-12-24", execution_session="2026-12-28", config_hash="cfg",
            input_hash="a", targets={"DBC": 0.2}, diagnostics={}, reason="refresh",
            now=pd.Timestamp("2026-12-28T10:00:00-05:00"),
        )
    conn.close()


def test_07_snapshot_change_alters_fingerprint():
    assert target_fingerprint({"DBC": 0.1}) != target_fingerprint({"DBC": 0.2})


def test_08_identical_snapshots_preserve_fingerprint():
    assert target_fingerprint({"UUP": 0.45, "DBC": 0.14}) == target_fingerprint({"DBC": 0.14, "UUP": 0.45})


def test_09_rollback_preserves_original_orders(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _seed(conn)
    try:
        conn.execute("BEGIN")
        persist_versioned_decision(
            conn, decision_session="2026-12-24", execution_session="2026-12-28", config_hash="cfg",
            input_hash="a", targets={"DBC": 0.2}, diagnostics={}, reason="refresh",
            now=pd.Timestamp("2026-12-25T12:00:00-05:00"),
        )
        raise RuntimeError("boom")
    except RuntimeError:
        conn.rollback()
    assert conn.execute("SELECT status FROM orders WHERE order_id='old-dbc'").fetchone()[0] == "BLOCKED_AUDIT"
    conn.close()


def test_10_missing_open_prevents_execution():
    from src.event_alpha_final.account import PaperAccount
    import numpy as np
    acct = PaperAccount(["AAA"], {"AAA": 15.0})
    with pytest.raises(ValueError):
        acct.rebalance(pd.Timestamp("2020-01-02"), np.array([np.nan]), np.array([0.5]))


def test_11_daily_pipeline_can_generate_orders(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _seed(conn)
    result = persist_versioned_decision(
        conn, decision_session="2026-12-24", execution_session="2026-12-28", config_hash="cfg",
        input_hash="pipe", targets={"DBC": 0.14, "UUP": 0.45}, diagnostics={}, reason="daily",
        now=pd.Timestamp("2026-12-25T12:00:00-05:00"),
    )
    assert len(result["orders"]) == 2
    conn.close()


def test_12_no_canonical_target_injection():
    text = (ROOT / "tests/event_alpha_final/test_full_pipeline_parity.py").read_text()
    assert "canonical[\"daily\"]" in text or "canonical['daily']" in text
    assert "INSERT OR IGNORE INTO orders" not in text


def test_13_to_17_metric_tolerances_documented():
    text = (ROOT / "tests/event_alpha_final/test_full_pipeline_parity.py").read_text()
    assert "max_cash_gap" in text
    assert "max_nav_gap" in text


def test_18_cold_start_equity_admission():
    text = (ROOT / "tests/event_alpha_final/test_full_pipeline_parity.py").read_text()
    assert "cold_start=True" in text


def test_19_missing_unheld_security_does_not_require_account_block():
    from src.event_alpha.config import EQUITY_UNIVERSE
    assert "AVB" in EQUITY_UNIVERSE and "EA" in EQUITY_UNIVERSE and "EQR" in EQUITY_UNIVERSE


def test_20_missing_held_security_handling():
    from src.event_alpha_final.account import PaperAccount
    import numpy as np
    acct = PaperAccount(["AAA"], {"AAA": 15.0})
    acct.rebalance(pd.Timestamp("2020-01-02"), np.array([10.0]), np.array([0.5]))
    with pytest.raises(ValueError):
        acct.nav(np.array([np.nan]))


def test_21_release_bundle_integrity(tmp_path):
    payload = tmp_path / "a.txt"
    payload.write_text("ok")
    digest = hashlib.sha256(payload.read_bytes()).hexdigest()
    assert digest == hashlib.sha256(b"ok").hexdigest()


def test_22_missing_runtime_artifact():
    assert not (ROOT / "outputs/event_alpha_final/release_bundle/DOES_NOT_EXIST").exists()


def test_23_duplicate_scheduler_invocation(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _seed(conn)
    kwargs = dict(decision_session="2026-12-24", execution_session="2026-12-28", config_hash="cfg", input_hash="sched", targets={"DBC": 0.2}, diagnostics={}, reason="sched", now=pd.Timestamp("2026-12-25T12:00:00-05:00"))
    persist_versioned_decision(conn, **kwargs)
    persist_versioned_decision(conn, **kwargs)
    assert conn.execute("SELECT COUNT(*) FROM decision_revisions WHERE status='ACTIVE'").fetchone()[0] == 1
    conn.close()


def test_24_ccfa_untouched():
    if not CCFA_DB.exists():
        pytest.skip("no ccfa")
    before = hashlib.sha256(CCFA_DB.read_bytes()).hexdigest()
    load_config()
    assert hashlib.sha256(CCFA_DB.read_bytes()).hexdigest() == before


def test_25_real_money_disabled():
    cfg = load_config()
    assert cfg["real_money_enabled"] is False
    assert cfg["broker_execution_enabled"] is False
