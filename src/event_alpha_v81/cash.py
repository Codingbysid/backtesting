"""Physical cash measurement. Sleeve residuals are not account cash."""

from __future__ import annotations

import numpy as np
import pandas as pd


def physical_capital_snapshot(
    nav,
    equity_values,
    defensive_values,
    cash_balance,
    reserved_cash=0.0,
    unsettled_cash=0.0,
    restricted_cash=0.0,
    estimated_fees=0.0,
):
    if not np.isfinite(nav) or nav <= 0:
        raise ValueError("Invalid NAV")

    equity = np.asarray(equity_values, dtype=float)
    defensive = np.asarray(defensive_values, dtype=float)

    if not np.isfinite(equity).all():
        raise ValueError("Invalid equity values")

    if not np.isfinite(defensive).all():
        raise ValueError("Invalid defensive values")

    if (equity < -1e-10).any():
        raise ValueError("Unexpected short equity")

    if (defensive < -1e-10).any():
        raise ValueError("Unexpected short ETF")

    cash_items = [
        cash_balance,
        reserved_cash,
        unsettled_cash,
        restricted_cash,
        estimated_fees,
    ]

    if not np.isfinite(cash_items).all():
        raise ValueError("Invalid cash inputs")

    if min(cash_items) < -1e-8:
        raise ValueError("Unexpected negative balance")

    unavailable = reserved_cash + unsettled_cash + restricted_cash
    if unavailable - cash_balance > 1e-8:
        raise ValueError("Unavailable balances exceed cash")

    invested = float(equity.sum() + defensive.sum())

    np.testing.assert_allclose(
        invested + cash_balance,
        nav,
        rtol=1e-9,
        atol=1e-6,
    )

    deployable = max(
        0.0,
        cash_balance - reserved_cash - unsettled_cash - restricted_cash - estimated_fees,
    )

    return {
        "equity_exposure": float(equity.sum() / nav),
        "defensive_exposure": float(defensive.sum() / nav),
        "gross_exposure": float(invested / nav),
        "cash_weight": float(cash_balance / nav),
        "deployable_cash_weight": float(deployable / nav),
        "reserved_cash": float(reserved_cash),
        "unsettled_cash": float(unsettled_cash),
        "restricted_cash": float(restricted_cash),
        "estimated_fees": float(estimated_fees),
    }


def legacy_sleeve_proxy(equity_allocation, defensive_allocation):
    equity_allocation = np.asarray(equity_allocation, dtype=float)
    defensive_allocation = np.asarray(defensive_allocation, dtype=float)
    return 1.0 - equity_allocation - defensive_allocation


def cash_difference_summary(proxy, physical, deployable):
    physical = pd.Series(physical, dtype=float)
    deployable = pd.Series(deployable, dtype=float).reindex(physical.index)
    proxy = pd.Series(np.asarray(proxy, dtype=float), index=physical.index)
    gap = physical - proxy
    return {
        "mean_proxy": float(proxy.mean()),
        "mean_physical": float(physical.mean()),
        "mean_deployable": float(deployable.mean()),
        "mean_gap": float(gap.mean()),
        "median_gap": float(gap.median()),
        "max_gap": float(gap.max()),
        "p05_gap": float(gap.quantile(0.05)),
        "p95_gap": float(gap.quantile(0.95)),
        "days_proxy_understates": int((gap > 1e-8).sum()),
        "share_proxy_understates": float((gap > 1e-8).mean()),
        "observations": int(len(gap)),
    }
