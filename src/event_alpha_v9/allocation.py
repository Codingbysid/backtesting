"""Predetermined V9 sleeve budgets. No post-result variants."""

from __future__ import annotations

import numpy as np
import pandas as pd


def budget_allocation(equity_returns, defensive_returns, equity_budget, defensive_budget, target_vol=0.08, extra_lag=1):
    if not equity_returns.index.equals(defensive_returns.index):
        raise ValueError("Component calendars differ")
    if equity_budget < 0 or defensive_budget < 0 or equity_budget + defensive_budget > 1.0 + 1e-12:
        raise ValueError("Invalid sleeve budget")
    mix = equity_budget * equity_returns.astype(float) + defensive_budget * defensive_returns.astype(float)
    lag = 1 + int(extra_lag)
    forecast = mix.shift(lag).rolling(63, min_periods=20).std(ddof=1) * np.sqrt(252.0)
    scale = (target_vol / forecast.replace(0.0, np.nan)).clip(lower=0.0, upper=1.0).fillna(1.0)
    weights = pd.DataFrame(
        {
            "equity": equity_budget * scale,
            "defensive": defensive_budget * scale,
        },
        index=mix.index,
    )
    if (weights.sum(axis=1) > 1.0 + 1e-10).any():
        raise ValueError("Budget leverage violation")
    return weights, forecast, scale
