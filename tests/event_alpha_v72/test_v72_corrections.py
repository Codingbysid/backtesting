"""V7.2 measurement-correction tests."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.event_alpha_v72.cash import actual_actual_fraction, cash_and_benchmark_returns, cash_interest_amount
from src.event_alpha_v72.frequency import funded_equity_frequency
from src.event_alpha_v72.validation import (
    calculate_growth_rates,
    comparable_sharpe,
    evaluate_frozen_gates,
    performance_metrics,
    positive_gate,
)

ROOT = Path(__file__).resolve().parents[2]


def test_excess_sharpe_same_benchmark_all_books():
    idx = pd.bdate_range("2020-01-02", periods=40)
    rf = pd.Series(0.00005, index=idx)
    a = pd.Series(np.linspace(-0.01, 0.02, len(idx)), index=idx)
    b = pd.Series(np.linspace(-0.005, 0.015, len(idx)), index=idx)
    left = comparable_sharpe(a, rf)
    right = comparable_sharpe(b, rf)
    assert np.isfinite(left["excess_sharpe"]) and np.isfinite(right["excess_sharpe"])
    assert left["net_sharpe"] != left["excess_sharpe"]


def test_zero_yield_still_deducts_risk_free_benchmark():
    idx = pd.bdate_range("2020-01-02", periods=30)
    net = pd.Series(0.001, index=idx)
    rf = pd.Series(0.0001, index=idx)
    metrics = performance_metrics(net, rf)
    assert metrics["excess_sharpe"] != metrics["net_sharpe"]
    assert metrics["excess_status"] == "OK"


def test_missing_rf_not_silently_replaced():
    idx = pd.bdate_range("2020-01-02", periods=10)
    net = pd.Series(0.001, index=idx)
    metrics = performance_metrics(net, None)
    assert np.isnan(metrics["excess_sharpe"])
    assert metrics["excess_status"] == "UNAVAILABLE"
    with pytest.raises(ValueError):
        comparable_sharpe(net, pd.Series([0.0] * 9, index=idx[:9]))


def test_no_hardcoded_funded_entries():
    text = (ROOT / "src/event_alpha_v72/run.py").read_text()
    assert "funded_equity_frequency" in text
    assert '"V72_1": (1133' not in text
    assert "equity_entries\": 1133" not in text


def test_zero_weight_event_not_counted():
    calendar = pd.bdate_range("2020-01-06", periods=10)
    ledger = pd.DataFrame(
        {
            "event_id": ["a", "b"],
            "asset_type": ["equity", "equity"],
            "execution_date": [calendar[0], calendar[1]],
            "applied_notional": [1000.0, 0.0],
            "is_new_event": [True, True],
        }
    )
    result = funded_equity_frequency(ledger, calendar)
    assert result["funded_entries"] == 1


def test_same_ticker_multiple_events():
    calendar = pd.bdate_range("2020-01-06", periods=10)
    ledger = pd.DataFrame(
        {
            "event_id": ["e1", "e2"],
            "asset_type": ["equity", "equity"],
            "execution_date": [calendar[0], calendar[1]],
            "applied_notional": [100.0, 100.0],
            "is_new_event": [True, True],
        }
    )
    assert funded_equity_frequency(ledger, calendar)["funded_entries"] == 2


def test_rebalance_not_new_entry():
    calendar = pd.bdate_range("2020-01-06", periods=10)
    ledger = pd.DataFrame(
        {
            "event_id": ["e1", "e1"],
            "asset_type": ["equity", "etf"],
            "execution_date": [calendar[0], calendar[2]],
            "applied_notional": [100.0, 500.0],
            "is_new_event": [True, False],
        }
    )
    assert funded_equity_frequency(ledger, calendar)["funded_entries"] == 1


def test_terminal_liquidation_no_extra_cash_day():
    sessions = pd.DatetimeIndex(["2020-01-02", "2020-01-03", "2020-01-06"])
    rates = pd.Series(0.02, index=sessions)
    frame = cash_and_benchmark_returns(rates, sessions)
    assert frame["year_fraction"].iloc[-1] == 0.0
    assert frame["risk_free_return"].iloc[-1] == 0.0


def test_leap_year_accrual():
    assert actual_actual_fraction("2020-01-01", "2020-01-02") == pytest.approx(1 / 366)
    assert actual_actual_fraction("2021-01-01", "2021-01-02") == pytest.approx(1 / 365)


def test_year_boundary_accrual():
    frac = actual_actual_fraction("2020-12-31", "2021-01-02")
    assert frac == pytest.approx(1 / 366 + 1 / 365)


def test_calendar_cagr_uses_elapsed_time():
    growth = calculate_growth_rates(100.0, 110.0, "2016-01-04", "2026-12-14", 2753)
    session_years = 2753 / 252.0
    calendar_years = (pd.Timestamp("2026-12-14") - pd.Timestamp("2016-01-04")).days / 365.2425
    assert growth["session_cagr"] == pytest.approx(1.1 ** (1 / session_years) - 1)
    assert growth["calendar_cagr"] == pytest.approx(1.1 ** (1 / calendar_years) - 1)
    assert growth["calendar_cagr"] != pytest.approx(growth["session_cagr"])


def test_expectancy_unavailable_distinct_from_failure():
    assert positive_gate(None) == "UNAVAILABLE"
    assert positive_gate(float("nan")) == "UNAVAILABLE"
    assert positive_gate(-0.01) == "FAIL"
    gates, verdict = evaluate_frozen_gates(
        {
            "net_sharpe": 1.6,
            "session_cagr": 0.12,
            "entries_per_week": 1.8,
            "max_drawdown": -0.05,
            "event_expectancy": None,
            "stress_sharpe": 1.0,
            "funded_entries": 1000,
            "weeks": 572,
        }
    )
    assert gates["expectancy"] == "UNAVAILABLE"
    assert verdict == "INCOMPLETE"


def test_cash_interest_uses_actual_actual():
    amount = cash_interest_amount(100_000, 0.02, "2021-01-04", "2021-01-05", annual_haircut=0.005)
    assert amount == pytest.approx(100_000 * 0.015 / 365)


def test_v1_and_prior_research_untouched():
    assert "event_alpha_v72" not in (ROOT / "src/event_alpha_v71/run.py").read_text()
    assert "event_alpha_v72" not in (ROOT / "src/event_alpha_v7/run.py").read_text()
    assert "event_alpha_v72" not in (ROOT / "event_v6/run.py").read_text()
