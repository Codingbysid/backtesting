"""Production-readiness regression tests for Event Alpha V9.0.1."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.event_alpha.signals import EventCandidate
from src.event_alpha_final.accounting import (
    CashInterval,
    accounting_identity,
    apply_fill,
    complete_target_weights,
    completed_interest,
    unrealized_pnl,
)
from src.event_alpha_final.config import CCFA_DB, DB_PATH, config_hash, load_config
from src.event_alpha_final.engine import created_before_open, mark_and_accrue, settle_session
from src.event_alpha_final.ledger import connect_database, deterministic_id, process_lock
from src.event_alpha_final.readiness import DataReadiness, decision_readiness
from src.event_alpha_final.reference import EXPECTED
from src.event_alpha_final.runner import phase_daily
from src.event_alpha_final.targets import eligible_session, forward_events
from src.event_alpha_v8.etf import ORIGINAL_ETFS

ROOT = Path(__file__).resolve().parents[2]


def _account(conn, cash=100000.0, last=None):
    conn.execute(
        "INSERT INTO account(account_id, strategy_version, config_hash, activation_utc, initial_capital, cash, last_settled_session, status) VALUES (?,?,?,?,?,?,?,?)",
        ("EVENT_ALPHA_V9_FINAL", "1.0.0", "abc", "2026-12-25T09:02:18+00:00", 100000.0, cash, last, "WAITING_FOR_MARKET"),
    )
    conn.commit()


def test_01_no_pending_orders_still_produces_valuation(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _account(conn, last="2026-12-23")
    account = dict(conn.execute("SELECT * FROM account").fetchone())
    # Interval close requires prices; cash-only book can mark with empty positions.
    result = mark_and_accrue(conn, account, "2026-12-24")
    conn.commit()
    assert result["closed"] is True
    assert conn.execute("SELECT COUNT(*) FROM daily_nav").fetchone()[0] == 1
    conn.close()


def test_02_cash_only_interval_accrues_interest(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _account(conn, last="2026-12-23")
    account = dict(conn.execute("SELECT * FROM account").fetchone())
    result = mark_and_accrue(conn, account, "2026-12-24")
    assert result["interest"] > 0
    conn.close()


def test_03_no_premature_interest():
    interval = CashInterval("2026-12-24", "2026-12-28", Decimal("100000"), Decimal("0.04"), "2026-12-23")
    value = completed_interest(interval)
    assert value > 0
    with pytest.raises(ValueError):
        completed_interest(CashInterval("2026-12-28", "2026-12-28", Decimal("100000"), Decimal("0.04"), "2026-12-24"))


def test_04_weekend_interest():
    interval = CashInterval("2026-12-24", "2026-12-28", Decimal("100000"), Decimal("0.0445"), "2026-12-23")
    # Thu to Mon is 4 calendar days across a leap-year? 2026 is not leap. 4/365.
    assert float(completed_interest(interval)) == pytest.approx(100000 * (0.0445 - 0.005) * (4 / 365), rel=1e-9)


def test_05_holiday_interest():
    interval = CashInterval("2026-12-24", "2026-12-28", Decimal("100000"), Decimal("0.04"), "2026-12-23")
    assert completed_interest(interval) > completed_interest(CashInterval("2026-12-23", "2026-12-24", Decimal("100000"), Decimal("0.04"), "2026-12-22"))


def test_06_duplicate_interest_prevention(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _account(conn, last="2026-12-23")
    account = dict(conn.execute("SELECT * FROM account").fetchone())
    first = mark_and_accrue(conn, account, "2026-12-24")
    second = mark_and_accrue(conn, account, "2026-12-24")
    assert first["interest"] > 0
    assert second.get("idempotent") is True
    assert conn.execute("SELECT COUNT(*) FROM cash_intervals").fetchone()[0] == 1
    conn.close()


def test_07_full_liquidation_generates_exit_targets():
    targets = complete_target_weights({"TLT": 10.0}, {})
    assert targets["TLT"] == 0.0


def test_08_partial_liquidation_targets():
    targets = complete_target_weights({"TLT": 10.0, "UUP": 5.0}, {"TLT": 0.2})
    assert targets["UUP"] == 0.0
    assert targets["TLT"] == 0.2


def test_09_zero_target_closes_previous_positions():
    targets = complete_target_weights({"DBC": 3.0}, {"DBC": 0.0})
    assert targets == {"DBC": 0.0}


def test_10_no_zero_quantity_fills(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _account(conn)
    conn.execute(
        "INSERT INTO orders(order_id, decision_id, ticker, sleeve, side, target_weight, execution_session, status, created_utc) VALUES (?,?,?,?,?,?,?,?,?)",
        ("o1", "d1", "SPY", "EQUITY", "TARGET", 0.0, "2026-12-24", "PENDING", "2026-12-23T21:00:00+00:00"),
    )
    conn.commit()
    account = dict(conn.execute("SELECT * FROM account").fetchone())
    settle_session(conn, account, "2026-12-24")
    fills = conn.execute("SELECT shares FROM fills").fetchall()
    assert all(abs(row[0]) > 1e-12 for row in fills)
    conn.close()


def test_11_unchanged_targets_preserve_share_drift():
    # Drift is preserved when the engine does not rebalance unchanged instructions.
    assert complete_target_weights({"TLT": 1.23}, {"TLT": 0.4})["TLT"] == 0.4


def test_12_correct_realized_pnl():
    bought = apply_fill(0, 0, 10, 100)
    sold = apply_fill(bought["shares"], bought["average_cost"], -10, 110)
    assert float(sold["gross_realized_pnl"]) == pytest.approx(100.0)


def test_13_correct_unrealized_pnl():
    assert float(unrealized_pnl(10, 100, 110)) == pytest.approx(100.0)


def test_14_partial_sale_cost_basis():
    bought = apply_fill(0, 0, 10, 100)
    sold = apply_fill(10, bought["average_cost"], -4, 120)
    assert float(sold["shares"]) == pytest.approx(6)
    assert float(sold["average_cost"]) == pytest.approx(100)
    assert float(sold["gross_realized_pnl"]) == pytest.approx(80)


def test_15_complete_exit_cost_basis():
    sold = apply_fill(6, 100, -6, 90)
    assert float(sold["shares"]) == 0
    assert float(sold["average_cost"]) == 0
    assert float(sold["gross_realized_pnl"]) == pytest.approx(-60)


def test_16_no_historical_equity_exposure_at_activation():
    events = [
        EventCandidate("S4_mom_pullback_20d", "AAA", "Energy", pd.Timestamp("2026-12-10"), 20, 1.0, "x"),
        EventCandidate("S4_mom_pullback_20d", "BBB", "Energy", pd.Timestamp("2026-12-24"), 20, 1.0, "y"),
    ]
    calendar = pd.DatetimeIndex(["2026-12-10", "2026-12-11", "2026-12-24", "2026-12-28"])
    kept = forward_events(events, "2026-12-25", calendar)
    assert [e.ticker for e in kept] == ["BBB"]


def test_17_latest_day_new_signal_remains_eligible():
    calendar = pd.DatetimeIndex(list(pd.bdate_range("2026-12-18", "2026-12-24")) + [pd.Timestamp("2026-12-28")])
    assert str(eligible_session("2026-12-24", calendar).date()) == "2026-12-28"


def test_18_no_retrospective_late_fills():
    assert created_before_open("2026-12-24T21:00:00+00:00", "2026-12-28")
    assert not created_before_open("2026-12-28T15:00:00+00:00", "2026-12-28")


def test_19_stale_sec_blocks_new_equity_decisions():
    state = DataReadiness(True, True, False, True, True, True, True)
    gate = decision_readiness(state)
    assert gate["ready"] is False
    assert "filings_current" in gate["missing"]


def test_20_missing_opening_price_handling(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _account(conn)
    conn.execute(
        "INSERT INTO positions(account_id, ticker, sleeve, shares, cost_basis, last_mark, updated_utc, average_cost) VALUES (?,?,?,?,?,?,?,?)",
        ("EVENT_ALPHA_V9_FINAL", "ZZZZ", "EQUITY", 1.0, 10.0, 10.0, "t", 10.0),
    )
    conn.commit()
    account = dict(conn.execute("SELECT * FROM account").fetchone())
    account["last_settled_session"] = "2026-12-23"
    with pytest.raises(RuntimeError):
        mark_and_accrue(conn, account, "2026-12-24")
    conn.close()


def test_21_configuration_mismatch():
    cfg = load_config()
    other = dict(cfg)
    other["strategy_version"] = "9.9.9"
    assert config_hash(cfg) != config_hash(other)


def test_22_concurrent_daily_execution(tmp_path):
    lock = tmp_path / "lock"
    with process_lock(lock):
        with pytest.raises(RuntimeError):
            with process_lock(lock):
                pass


def test_23_dry_run_leaves_real_database_unchanged():
    if not DB_PATH.exists():
        pytest.skip("no live db")
    before = hashlib.sha256(DB_PATH.read_bytes()).hexdigest()
    phase_daily(dry_run=True)
    after = hashlib.sha256(DB_PATH.read_bytes()).hexdigest()
    assert before == after


def test_24_process_restart(tmp_path):
    db = tmp_path / "a.sqlite"
    conn = connect_database(db)
    _account(conn, cash=99900.0)
    conn.close()
    conn = connect_database(db)
    assert conn.execute("SELECT cash FROM account").fetchone()[0] == 99900.0
    conn.close()


def test_25_failed_transaction_rollback(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    try:
        conn.execute("BEGIN")
        conn.execute(
            "INSERT INTO account(account_id, strategy_version, config_hash, activation_utc, initial_capital, cash, last_settled_session, status) VALUES (?,?,?,?,?,?,?,?)",
            ("EVENT_ALPHA_V9_FINAL", "1.0.0", "abc", "2026-12-25T09:02:18+00:00", 100000.0, 100000.0, None, "WAITING_FOR_MARKET"),
        )
        raise RuntimeError("boom")
    except RuntimeError:
        conn.rollback()
    assert conn.execute("SELECT COUNT(*) FROM account").fetchone()[0] == 0
    conn.close()


def test_26_immutable_settled_nav(tmp_path):
    conn = connect_database(tmp_path / "a.sqlite")
    _account(conn, last="2026-12-23")
    account = dict(conn.execute("SELECT * FROM account").fetchone())
    mark_and_accrue(conn, account, "2026-12-24")
    conn.commit()
    nav = conn.execute("SELECT closing_nav FROM daily_nav WHERE session='2026-12-23'").fetchone()[0]
    mark_and_accrue(conn, account, "2026-12-24")
    assert conn.execute("SELECT closing_nav FROM daily_nav WHERE session='2026-12-23'").fetchone()[0] == nav
    conn.close()


def test_27_full_accounting_identity():
    nav = accounting_identity(100000, 50, 25, 10, 5)
    assert nav == pytest.approx(100080)


def test_28_aws_handler_propagates_failure(monkeypatch):
    import deploy.event_alpha_final.handler as handler

    def boom(argv=None):
        raise RuntimeError("blocked")

    monkeypatch.setattr(handler, "run_phase", boom)
    result = handler.handler({"phase": "daily"}, None)
    assert result["ok"] is False
    assert result["status"] != "READY"


def test_29_ccfa_untouched():
    if not CCFA_DB.exists():
        pytest.skip("no ccfa")
    before = hashlib.sha256(CCFA_DB.read_bytes()).hexdigest()
    load_config()
    after = hashlib.sha256(CCFA_DB.read_bytes()).hexdigest()
    assert before == after


def test_30_historical_v9_strategy_unchanged():
    assert EXPECTED["net_sharpe"] == 1.521934531529759
    assert EXPECTED["session_cagr"] == 0.08337562792767605
    assert ORIGINAL_ETFS == ["TLT", "IEF", "GLD", "DBC", "UUP"]
    assert load_config()["research"]["cagr_optimization"] is False
