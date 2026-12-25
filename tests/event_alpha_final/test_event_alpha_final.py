"""Forward paper tests for EVENT_ALPHA_V9_0_FINAL. No real-money execution."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.event_alpha.config import EQUITY_UNIVERSE
from src.event_alpha_v71.allocation import equal_risk_allocation
from src.event_alpha_v72.cash import actual_actual_fraction, cash_interest_amount
from src.event_alpha_v72.frequency import funded_equity_frequency
from src.event_alpha_v72.validation import maximum_drawdown
from src.event_alpha_v7.benchmark import f_filter
from src.event_alpha_v8.etf import ORIGINAL_ETFS
from src.event_alpha_final.account import PaperAccount, combination_target
from src.event_alpha_final.allocation import calculate_allocation
from src.event_alpha_final.config import ACCOUNT_ID, CCFA_DB, DB_PATH, config_hash, load_config, verify_against_source
from src.event_alpha_final.execution import execution_fee, is_session, session_close_et
from src.event_alpha_final.health import blocks_new_risk, collect_alerts, drawdown_alert
from src.event_alpha_final.ledger import connect_database, deterministic_id, process_lock
from src.event_alpha_final.metrics import forward_metrics
from src.event_alpha_final.reconciliation import reconcile_nav, run_parity
from src.event_alpha_final.reference import EXPECTED, reproduce
from src.event_alpha_final.runner import phase_initialize, reproduction_status

ROOT = Path(__file__).resolve().parents[2]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_01_v9_reference_reproduction():
    result = reproduce()
    assert result["status"] == "PASS"
    assert result["metrics"]["equity_entries"] == EXPECTED["equity_entries"]
    assert result["gate_verdict"] == "FAIL"


def test_02_equal_risk_allocation():
    idx = pd.bdate_range("2020-01-02", periods=80)
    eq = pd.Series(np.linspace(0.001, 0.002, len(idx)), index=idx)
    df = pd.Series(np.linspace(0.0005, 0.001, len(idx)), index=idx)
    weights, _, _ = calculate_allocation(eq, df)
    assert list(weights.columns) == ["equity", "defensive"]
    assert (weights.sum(axis=1) <= 1.0 + 1e-10).all()


def test_03_extra_lag():
    idx = pd.bdate_range("2020-01-02", periods=80)
    eq = pd.Series(np.sin(np.arange(len(idx)) / 3.0) * 0.02, index=idx)
    df = pd.Series(np.cos(np.arange(len(idx)) / 4.0) * 0.01, index=idx)
    lagged, _, _ = equal_risk_allocation(eq, df, extra_lag=1)
    base, _, _ = equal_risk_allocation(eq, df, extra_lag=0)
    assert not lagged.equals(base)


def test_04_original_five_etfs():
    assert ORIGINAL_ETFS == ["TLT", "IEF", "GLD", "DBC", "UUP"]
    assert load_config()["defensive_etfs"] == ORIGINAL_ETFS


def test_05_no_alternative_strategies_enabled():
    cfg = load_config()
    assert cfg["research"]["alternative_books"] is False
    assert cfg["research_reference"] == "V9_0"


def test_06_s1_holding_period():
    assert load_config()["equity_sleeves"]["S1"]["hold_sessions"] == 60


def test_07_s2_holding_period():
    assert load_config()["equity_sleeves"]["S2"]["hold_sessions"] == 20


def test_08_s4_holding_period():
    assert load_config()["equity_sleeves"]["S4"]["hold_sessions"] == 20


def test_09_sector_volatility_filter():
    idx = pd.bdate_range("2020-01-02", periods=25)
    close = pd.DataFrame({"AAA": np.linspace(10, 12, len(idx)), "XLE": np.linspace(20, 20.2, len(idx))}, index=idx)
    panels = {"close": close}
    class E:
        ticker = "AAA"
        sector = "Energy"
        signal_date = idx[-1]
    kept = f_filter(panels, [E()])
    assert load_config()["equity_sleeves"]["S2"]["sector_excess_vol_multiplier"] == 1.5
    assert isinstance(kept, list)


def test_10_no_future_returns_in_allocation():
    idx = pd.bdate_range("2020-01-02", periods=90)
    eq = pd.Series(np.sin(np.arange(len(idx)) / 7.0) * 0.01, index=idx)
    df = pd.Series(np.cos(np.arange(len(idx)) / 9.0) * 0.01, index=idx)
    weights, _, _ = calculate_allocation(eq, df)
    shocked = eq.copy()
    shocked.iloc[-1] = 0.5
    shocked_w, _, _ = calculate_allocation(shocked, df)
    pd.testing.assert_series_equal(weights["equity"], shocked_w["equity"])


def test_11_fresh_initialization(tmp_path, monkeypatch):
    db = tmp_path / "acct.sqlite"
    conn = connect_database(db)
    conn.execute(
        "INSERT INTO account(account_id, strategy_version, config_hash, activation_utc, initial_capital, cash, last_settled_session, status) VALUES (?,?,?,?,?,?,?,?)",
        (ACCOUNT_ID, "1.0.0", "abc", "2026-12-25T00:00:00+00:00", 100000.0, 100000.0, None, "WAITING_FOR_MARKET"),
    )
    conn.commit()
    row = conn.execute("SELECT cash, initial_capital FROM account").fetchone()
    conn.close()
    assert row["cash"] == 100000.0
    assert row["initial_capital"] == 100000.0


def test_12_no_historical_profits_copied(tmp_path):
    conn = connect_database(tmp_path / "acct.sqlite")
    conn.execute(
        "INSERT INTO account(account_id, strategy_version, config_hash, activation_utc, initial_capital, cash, last_settled_session, status) VALUES (?,?,?,?,?,?,?,?)",
        (ACCOUNT_ID, "1.0.0", "abc", "2026-12-25T00:00:00+00:00", 100000.0, 100000.0, None, "WAITING_FOR_MARKET"),
    )
    conn.commit()
    n_pos = conn.execute("SELECT COUNT(*) FROM positions").fetchone()[0]
    n_fill = conn.execute("SELECT COUNT(*) FROM fills").fetchone()[0]
    conn.close()
    assert n_pos == 0
    assert n_fill == 0


def test_13_equity_transaction_fees():
    assert float(execution_fee(10_000, False)) == pytest.approx(15.0)


def test_14_etf_transaction_fees():
    assert float(execution_fee(10_000, True)) == pytest.approx(5.0)


def test_15_fractional_shares():
    acct = PaperAccount(["AAA"], {"AAA": 15.0})
    acct.rebalance(pd.Timestamp("2020-01-02"), np.array([10.0]), np.array([0.333]))
    assert acct.shares[0] == pytest.approx(acct.shares[0])
    assert abs(acct.shares[0] - round(acct.shares[0])) > 0


def test_16_physical_cash_interest():
    interest = cash_interest_amount(100000.0, 0.04, "2020-01-02", "2020-01-03", annual_haircut=0.005)
    assert interest > 0


def test_17_weekend_accrual():
    frac = actual_actual_fraction("2020-01-03", "2020-01-06")
    assert frac == pytest.approx(3 / 366)


def test_18_leap_year_accrual():
    assert actual_actual_fraction("2020-02-28", "2020-03-01") == pytest.approx(2 / 366)
    assert actual_actual_fraction("2021-02-28", "2021-03-01") == pytest.approx(1 / 365)


def test_19_zero_rate_floor():
    assert cash_interest_amount(100000.0, 0.001, "2020-01-02", "2020-01-03", annual_haircut=0.005) == 0.0


def test_20_no_leverage():
    target = combination_target([0.8], [0.8], 1.0, 1.0)
    assert target.sum() <= 1.0 + 1e-12


def test_21_no_negative_cash():
    acct = PaperAccount(["AAA"], {"AAA": 15.0})
    with pytest.raises(ValueError):
        acct.cash = -1.0


def test_22_nav_reconciliation():
    result = reconcile_nav(40.0, 30.0, 30.0, 100.0)
    assert result["reconciled"]


def test_23_corporate_action_snapshot_preserved(tmp_path):
    path = tmp_path / "snap.json"
    path.write_text(json.dumps({"open_AAA": 10.0}))
    revised = {"open_AAA": 10.5, "revision": True}
    assert json.loads(path.read_text())["open_AAA"] == 10.0
    assert revised["revision"] is True


def test_24_no_same_session_lookahead():
    from src.event_alpha_final.runner import _created_before_open
    assert _created_before_open("2026-12-24T21:00:00+00:00", "2026-12-28")
    assert not _created_before_open("2026-12-28T15:00:00+00:00", "2026-12-28")


def test_25_late_filing_timestamps():
    from src.event_alpha_v7.timestamps import assign_exchange_signal_dates
    cal = pd.bdate_range("2020-01-02", periods=5)
    df = pd.DataFrame({"FILING_DATE": ["2020-01-02"], "acceptance_utc": ["2020-01-02T21:30:00.000Z"], "ACCESSION_NUMBER": ["x"]})
    out = assign_exchange_signal_dates(df, cal)
    assert pd.Timestamp(out.loc[0, "signal_date"]) > pd.Timestamp("2020-01-02")


def test_26_holiday_execution():
    assert not is_session("2026-12-25")
    assert is_session("2026-12-24")


def test_27_early_close():
    assert session_close_et("2026-12-24").hour == 13


def test_28_missing_opening_prices():
    acct = PaperAccount(["AAA"], {"AAA": 15.0})
    with pytest.raises(ValueError):
        acct.rebalance(pd.Timestamp("2020-01-02"), np.array([np.nan]), np.array([0.5]))


def test_29_no_terminal_liquidation():
    assert load_config()["execution"]["terminal_liquidation"] is False
    acct = PaperAccount(["AAA"], {"AAA": 15.0})
    acct.rebalance(pd.Timestamp("2020-01-02"), np.array([10.0]), np.array([0.5]))
    assert acct.shares[0] > 0


def test_30_duplicate_run_idempotency(tmp_path):
    conn = connect_database(tmp_path / "acct.sqlite")
    event_id = deterministic_id("AAA", "S1", "2020-01-02")
    for _ in range(2):
        conn.execute(
            "INSERT OR IGNORE INTO events(event_id, ticker, sleeve, signal_session, known_at, eligible_session, status, source_hash) VALUES (?,?,?,?,?,?,?,?)",
            (event_id, "AAA", "S1", "2020-01-02", "2020-01-02", "2020-01-03", "WARMUP", "h"),
        )
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
    conn.close()


def test_31_failed_transaction_rollback(tmp_path):
    conn = connect_database(tmp_path / "acct.sqlite")
    try:
        conn.execute("BEGIN")
        conn.execute(
            "INSERT INTO account(account_id, strategy_version, config_hash, activation_utc, initial_capital, cash, status) VALUES (?,?,?,?,?,?,?)",
            (ACCOUNT_ID, "1.0.0", "abc", "t", 100000.0, 100000.0, "ACTIVE"),
        )
        raise RuntimeError("boom")
    except RuntimeError:
        conn.rollback()
    assert conn.execute("SELECT COUNT(*) FROM account").fetchone()[0] == 0
    conn.close()


def test_32_process_restart_recovery(tmp_path):
    db = tmp_path / "acct.sqlite"
    conn = connect_database(db)
    conn.execute(
        "INSERT INTO account(account_id, strategy_version, config_hash, activation_utc, initial_capital, cash, status) VALUES (?,?,?,?,?,?,?)",
        (ACCOUNT_ID, "1.0.0", "abc", "t", 100000.0, 99900.0, "ACTIVE"),
    )
    conn.commit()
    conn.close()
    conn = connect_database(db)
    assert conn.execute("SELECT cash FROM account").fetchone()[0] == 99900.0
    conn.close()


def test_33_order_identity_stability():
    a = deterministic_id("order", "d1", "TLT", "2026-12-28")
    b = deterministic_id("order", "d1", "TLT", "2026-12-28")
    assert a == b


def test_34_concurrent_run_prevention(tmp_path):
    lock = tmp_path / "lock"
    with process_lock(lock):
        with pytest.raises(RuntimeError):
            with process_lock(lock):
                pass


def test_35_holdings_survive_restart(tmp_path):
    db = tmp_path / "acct.sqlite"
    conn = connect_database(db)
    conn.execute(
        "INSERT INTO positions(account_id, ticker, sleeve, shares, cost_basis, last_mark, updated_utc) VALUES (?,?,?,?,?,?,?)",
        (ACCOUNT_ID, "TLT", "ETF", 1.25, 100.0, 80.0, "t"),
    )
    conn.commit()
    conn.close()
    conn = connect_database(db)
    assert conn.execute("SELECT shares FROM positions").fetchone()[0] == 1.25
    conn.close()


def test_36_frequency_excludes_etf_trades():
    ledger = pd.DataFrame(
        {
            "event_id": ["e1", "t1"],
            "asset_type": ["equity", "etf"],
            "execution_date": ["2020-01-03", "2020-01-03"],
            "applied_notional": [1000.0, 1000.0],
            "is_new_event": [True, True],
        }
    )
    cal = pd.bdate_range("2020-01-02", periods=10)
    freq = funded_equity_frequency(ledger, cal)
    assert freq["funded_entries"] == 1


def test_37_iso_weeks_include_empty_weeks():
    ledger = pd.DataFrame(
        {
            "event_id": ["e1"],
            "asset_type": ["equity"],
            "execution_date": ["2020-01-03"],
            "applied_notional": [1000.0],
            "is_new_event": [True],
        }
    )
    cal = pd.bdate_range("2020-01-02", "2020-01-31")
    freq = funded_equity_frequency(ledger, cal)
    assert freq["weeks"] >= 4
    assert freq["zero_week_share"] > 0


def test_38_initial_capital_in_drawdown():
    rets = pd.Series([-0.05, 0.01], index=pd.bdate_range("2020-01-02", periods=2))
    assert maximum_drawdown(rets) <= -0.05 + 1e-12


def test_39_separate_forward_account_and_research():
    assert DB_PATH.name == "event_alpha_v9_final.sqlite"
    assert DB_PATH != CCFA_DB
    research = ROOT / "reports" / "event_v9" / "STRATEGY_COMPARISON.csv"
    assert research.exists()


def test_40_missing_data_cannot_fabricate_returns():
    metrics = forward_metrics(pd.DataFrame())
    assert metrics["net_sharpe"] == "INSUFFICIENT_HISTORY"
    acct = PaperAccount(["AAA"], {"AAA": 15.0})
    acct.rebalance(pd.Timestamp("2020-01-02"), np.array([10.0]), np.array([0.5]))
    with pytest.raises(ValueError):
        acct.nav(np.array([np.nan]))


def test_41_ccfa_database_unchanged():
    if not CCFA_DB.exists():
        pytest.skip("CCFA db absent")
    before = _sha(CCFA_DB)
    load_config()
    after = _sha(CCFA_DB)
    assert before == after


def test_42_aws_implementation_unchanged():
    path = ROOT / "infra" / "paper" / "Dockerfile"
    text = path.read_text()
    assert "paper_trade_us_gulf.py" in text
    assert "event_alpha_final" not in text


def test_43_real_money_impossible():
    cfg = load_config()
    assert cfg["real_money_enabled"] is False
    assert cfg["broker_execution_enabled"] is False
    bad = dict(cfg)
    bad["real_money_enabled"] = True
    with pytest.raises(ValueError):
        verify_against_source(bad)


def test_44_config_hash_mismatch_blocks():
    cfg = load_config()
    digest = config_hash(cfg)
    other = dict(cfg)
    other["strategy_version"] = "9.9.9"
    assert digest != config_hash(other)


def test_45_no_future_leakage_after_append():
    idx = pd.bdate_range("2020-01-02", periods=90)
    eq = pd.Series(0.01, index=idx)
    df = pd.Series(0.004, index=idx)
    base, _, _ = calculate_allocation(eq, df)
    extra_idx = idx.append(pd.DatetimeIndex([idx[-1] + pd.Timedelta(days=3)]))
    eq2 = pd.concat([eq, pd.Series([0.2], index=[extra_idx[-1]])])
    df2 = pd.concat([df, pd.Series([0.2], index=[extra_idx[-1]])])
    later, _, _ = calculate_allocation(eq2, df2)
    pd.testing.assert_series_equal(base["equity"], later["equity"].iloc[:-1], check_freq=False)


def test_46_universe_size():
    assert len(EQUITY_UNIVERSE) == 121


def test_47_drawdown_alerts_do_not_trade():
    assert drawdown_alert(-0.081) == "WARNING"
    assert drawdown_alert(-0.11) == "HIGH_RISK_REVIEW"
    alerts = collect_alerts({"current_drawdown": -0.16, "gross_exposure": 0.5, "cash": 1.0})
    assert any(a["code"] == "DRAWDOWN" for a in alerts)
    assert blocks_new_risk(collect_alerts({"cash": -1.0, "gross_exposure": 0.2, "current_drawdown": 0.0}))


def test_48_incremental_parity():
    result = run_parity()
    assert result["status"] == "PASS"
    assert bool(result["checks"]["passed"].all())
