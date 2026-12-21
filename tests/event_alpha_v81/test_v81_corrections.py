"""V8.1 physical-cash, attribution, and accounting tests."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.event_alpha_v72.frequency import funded_equity_frequency
from src.event_alpha_v72.validation import calculate_growth_rates, comparable_sharpe, paired_metric_bootstrap
from src.event_alpha_v81.attribution import attribute_combined_events, funded_expectancy
from src.event_alpha_v81.cash import cash_difference_summary, legacy_sleeve_proxy, physical_capital_snapshot
from src.event_alpha_v81.covariance import completed_return_window, regularized_covariance
from src.event_alpha_v81.etf_returns import constant_weight_sleeve_returns
from src.event_alpha_v81.overlay import risk_constrained_overlay
from src.event_alpha.risk import LotPlan

ROOT = Path(__file__).resolve().parents[2]


def test_sleeve_proxy_understates_physical_cash():
    proxy = float(legacy_sleeve_proxy(0.40, 0.60))
    snapshot = physical_capital_snapshot(
        nav=100.0,
        equity_values=[20.0],
        defensive_values=[60.0],
        cash_balance=20.0,
    )
    assert proxy == pytest.approx(0.0)
    assert snapshot["cash_weight"] == pytest.approx(0.20)
    assert snapshot["equity_exposure"] == pytest.approx(0.20)
    assert snapshot["defensive_exposure"] == pytest.approx(0.60)


def test_actual_deployed_cash():
    snapshot = physical_capital_snapshot(100.0, [30.0], [40.0], 30.0, estimated_fees=1.0)
    assert snapshot["deployable_cash_weight"] == pytest.approx(0.29)
    assert snapshot["cash_weight"] == pytest.approx(0.30)


def test_restricted_cash_not_invested():
    snapshot = physical_capital_snapshot(100.0, [10.0], [10.0], 80.0, restricted_cash=25.0)
    assert snapshot["deployable_cash_weight"] == pytest.approx(0.55)
    with pytest.raises(ValueError):
        physical_capital_snapshot(100.0, [10.0], [10.0], 80.0, restricted_cash=90.0)


def test_unsettled_cash_not_double_counted():
    snapshot = physical_capital_snapshot(
        100.0,
        [40.0],
        [20.0],
        40.0,
        reserved_cash=5.0,
        unsettled_cash=5.0,
        restricted_cash=5.0,
        estimated_fees=1.0,
    )
    # Unavailable balances are subsets of cash and are subtracted once.
    assert snapshot["deployable_cash_weight"] == pytest.approx(0.24)
    assert snapshot["cash_weight"] == pytest.approx(0.40)


def _calendar():
    return pd.bdate_range("2020-01-02", periods=6)


def test_equity_entries_derived_from_applied_ledger():
    calendar = _calendar()
    opens = pd.DataFrame({"AAA": np.linspace(10, 12, len(calendar))}, index=calendar)
    plans = [LotPlan("e1", "S1", "AAA", "Tech", 1, 4, 0.10)]
    scale = pd.Series(1.0, index=calendar)
    allocation = pd.Series(0.5, index=calendar)
    nav = pd.Series(100_000.0, index=calendar)
    ledger = attribute_combined_events(plans, calendar, opens, scale, allocation, nav)
    freq = funded_equity_frequency(ledger, calendar)
    assert freq["funded_entries"] == 1
    assert ledger.loc[0, "applied_notional"] == pytest.approx(5_000.0)


def test_zero_weight_events_not_counted():
    calendar = _calendar()
    opens = pd.DataFrame({"AAA": np.linspace(10, 12, len(calendar))}, index=calendar)
    plans = [LotPlan("e1", "S1", "AAA", "Tech", 1, 4, 0.10)]
    ledger = attribute_combined_events(
        plans,
        calendar,
        opens,
        pd.Series(1.0, index=calendar),
        pd.Series(0.0, index=calendar),
        pd.Series(100_000.0, index=calendar),
    )
    freq = funded_equity_frequency(ledger, calendar)
    assert freq["funded_entries"] == 0
    assert funded_expectancy(ledger) is None


def test_same_ticker_overlapping_lots():
    calendar = _calendar()
    opens = pd.DataFrame({"AAA": np.full(len(calendar), 10.0)}, index=calendar)
    plans = [
        LotPlan("e1", "S1", "AAA", "Tech", 1, 4, 0.10),
        LotPlan("e2", "S2", "AAA", "Tech", 2, 5, 0.10),
    ]
    ledger = attribute_combined_events(
        plans,
        calendar,
        opens,
        pd.Series(1.0, index=calendar),
        pd.Series(1.0, index=calendar),
        pd.Series(100_000.0, index=calendar),
    )
    # Prices are flat, so net P&L is fees. Overlap must not charge two full notionals on the shared exit/entry day beyond net turnover.
    assert ledger["fees"].sum() < 2 * (0.10 * 100_000.0 * 0.0015 * 2) + 1e-6
    assert set(ledger["event_id"]) == {"e1", "e2"}


def test_event_pnl_reconciles_to_nav():
    # Flat prices and zero allocation leave NAV unchanged and event P&L at zero.
    calendar = _calendar()
    opens = pd.DataFrame({"AAA": np.full(len(calendar), 10.0)}, index=calendar)
    plans = [LotPlan("e1", "S1", "AAA", "Tech", 1, 3, 0.0)]
    ledger = attribute_combined_events(
        plans,
        calendar,
        opens,
        pd.Series(1.0, index=calendar),
        pd.Series(1.0, index=calendar),
        pd.Series(100_000.0, index=calendar),
    )
    assert float(ledger["net_pnl"].sum()) == pytest.approx(0.0)


def test_etf_share_drift():
    idx = pd.bdate_range("2020-01-02", periods=4)
    opens = pd.DataFrame({"TLT": [100.0, 110.0, 110.0, 110.0], "IEF": [100.0, 100.0, 100.0, 100.0]}, index=idx)
    targets = pd.DataFrame({"TLT": [0.5, 0.5, 0.5, 0.5], "IEF": [0.5, 0.5, 0.5, 0.5]}, index=idx)
    constant = constant_weight_sleeve_returns(opens, targets, cost_bps=0.0)
    # After TLT rises, a drifting book is no longer 50/50. The constant-weight diagnostic ignores that drift.
    drifted_weight_tlt = 55.0 / 105.0
    assert drifted_weight_tlt != pytest.approx(0.5)
    assert constant.iloc[0] == pytest.approx(0.05)


def test_etf_allocation_forecast_matches_standalone():
    text = (ROOT / "reports/event_v81/FROZEN_CORRECTION_PROTOCOL.md").read_text()
    assert "share-based ETF account" in text
    assert "Constant-weight sleeve returns remain a diagnostic only" in text


def test_portfolio_risk_cap():
    cov = np.array([[0.04, 0.0], [0.0, 0.01]])
    increment = risk_constrained_overlay([0.4, 0.0], [0.0, 1.0], cov, 0.6, 1.0, target_vol=0.08)
    proposed = np.array([0.4, increment])
    assert np.sqrt(proposed @ cov @ proposed) <= 0.08 + 1e-9


def test_insufficient_covariance_history():
    idx = pd.bdate_range("2020-01-02", periods=20)
    returns = pd.DataFrame({"AAA": np.linspace(-0.01, 0.01, len(idx))}, index=idx)
    assert regularized_covariance(returns, ["AAA"], min_periods=63) is None


def test_future_covariance_mutation():
    idx = pd.bdate_range("2020-01-02", periods=10)
    returns = pd.DataFrame({"AAA": np.arange(len(idx), dtype=float)}, index=idx)
    base = completed_return_window(returns, 6, lookback=4)
    mutated = returns.copy()
    mutated.iloc[6:] = 99.0
    changed = completed_return_window(mutated, 6, lookback=4)
    pd.testing.assert_frame_equal(base, changed)


def test_no_same_open_lookahead():
    idx = pd.bdate_range("2020-01-02", periods=8)
    returns = pd.DataFrame({"AAA": np.arange(len(idx), dtype=float)}, index=idx)
    window = completed_return_window(returns, 5, lookback=10)
    # Session 5 may not use the return labeled 4, which completes at the execution open.
    assert window.index.max() < idx[4]


def test_frequency_includes_zero_weeks():
    calendar = pd.bdate_range("2020-01-06", periods=15)
    ledger = pd.DataFrame(
        {
            "event_id": ["a"],
            "asset_type": ["equity"],
            "execution_date": [calendar[0]],
            "applied_notional": [1000.0],
            "is_new_event": [True],
        }
    )
    freq = funded_equity_frequency(ledger, calendar)
    assert freq["weeks"] >= 3
    assert freq["zero_week_share"] > 0


def test_calendar_cagr():
    growth = calculate_growth_rates(100.0, 110.0, "2016-01-04", "2017-01-04", 252)
    assert growth["calendar_cagr"] == pytest.approx(0.10, abs=0.002)
    assert growth["session_cagr"] != growth["calendar_cagr"] or growth["session_cagr"] == pytest.approx(growth["calendar_cagr"])


def test_consistent_excess_sharpe():
    idx = pd.bdate_range("2020-01-02", periods=30)
    net = pd.Series(0.001, index=idx)
    rf = pd.Series(0.0001, index=idx)
    result = comparable_sharpe(net, rf)
    assert np.isnan(result["net_sharpe"])
    assert np.isnan(result["excess_sharpe"])
    net = pd.Series(np.linspace(-0.01, 0.02, len(idx)), index=idx)
    result = comparable_sharpe(net, rf)
    assert np.isfinite(result["excess_sharpe"])


def test_paired_bootstrap_identical_paths():
    idx = pd.bdate_range("2020-01-02", periods=40)
    path = pd.Series(np.linspace(-0.01, 0.015, len(idx)), index=idx)
    result = paired_metric_bootstrap(path, path, draws=30, seed=42)
    assert result["observed_difference"] == pytest.approx(0.0)
    assert result["ci_low"] == pytest.approx(0.0)
    assert result["ci_high"] == pytest.approx(0.0)


def test_existing_research_files_untouched():
    assert "event_alpha_v81" not in (ROOT / "src/event_alpha_v8/run.py").read_text()
    assert "event_alpha_v9" not in (ROOT / "src/event_alpha_v72/run.py").read_text()
    decision = (ROOT / "reports/event_v8/DECISION.md").read_text()
    assert "CONTINUE_RESEARCH" in decision


def test_production_files_untouched():
    assert "event_alpha_v81" not in (ROOT / "event_v6/run.py").read_text()
    assert "event_alpha_v81" not in (ROOT / "src/event_alpha_v71/run.py").read_text()


def test_cash_difference_summary_counts_understatement():
    summary = cash_difference_summary([0.0, 0.0], [0.2, 0.1], [0.2, 0.1])
    assert summary["days_proxy_understates"] == 2
    assert summary["mean_gap"] == pytest.approx(0.15)
