"""Frozen V9_0 equal-risk allocation."""

from src.event_alpha_v71.allocation import equal_risk_allocation


def calculate_allocation(equity_returns, defensive_returns):
    allocation, diagnostics, auxiliary = equal_risk_allocation(
        equity_returns,
        defensive_returns,
        lookback=63,
        min_periods=20,
        target_vol=0.08,
        extra_lag=1,
    )
    return allocation, diagnostics, auxiliary
