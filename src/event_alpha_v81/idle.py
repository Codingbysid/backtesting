"""Idle-capital increments from sleeve or physical cash."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha_v8.allocation import permitted_defensive_increment


def two_sleeve_covariance(equity_returns, defensive_returns, session_index, lookback=126, min_periods=63):
    both = pd.concat({"equity": equity_returns, "defensive": defensive_returns}, axis=1)
    stop = max(session_index - 1, 0)
    completed = both.iloc[max(stop - lookback, 0) : stop].dropna()
    if len(completed) < min_periods:
        return None
    covariance = completed.cov().to_numpy(dtype=float) * 252.0
    if not np.isfinite(covariance).all():
        return None
    covariance = 0.75 * covariance + 0.25 * np.diag(np.diag(covariance))
    return covariance


def idle_increment_at(
    equity_allocation,
    defensive_allocation,
    available_cash,
    equity_returns,
    defensive_returns,
    session_index,
    deployment_fraction=0.50,
    target_vol=0.08,
):
    covariance = two_sleeve_covariance(equity_returns, defensive_returns, session_index)
    if covariance is None or available_cash <= 0:
        return 0.0
    current = np.array([float(equity_allocation), float(defensive_allocation)])
    direction = np.array([0.0, 1.0])
    return permitted_defensive_increment(
        current,
        direction,
        covariance,
        available_cash,
        target_vol=target_vol,
        deployment_fraction=deployment_fraction,
    )
