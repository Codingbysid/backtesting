"""Causal allocation and the legacy combination-cost overlay."""

from __future__ import annotations

import numpy as np
import pandas as pd


def equal_risk_allocation(
    equity_returns,
    defensive_returns,
    lookback=63,
    min_periods=20,
    target_vol=0.08,
    extra_lag=0,
):
    """Allocation weights for each labeled interval.

    extra_lag=0 reproduces the V7 shift(1) convention.
    extra_lag=1 uses only returns completed before the execution open.
    """
    if not equity_returns.index.equals(defensive_returns.index):
        raise ValueError("Component calendars differ")
    r = pd.concat({"equity": equity_returns, "defensive": defensive_returns}, axis=1).astype(float)
    if not np.isfinite(r.to_numpy()).all():
        raise ValueError("Invalid component returns")
    lag = 1 + int(extra_lag)
    lagged_vol = r.shift(lag).rolling(lookback, min_periods=min_periods).std(ddof=1)
    inv = 1.0 / lagged_vol.replace(0.0, np.nan)
    equity_weight = (inv["equity"] / (inv["equity"] + inv["defensive"])).fillna(0.5)
    base_weights = pd.DataFrame({"equity": equity_weight, "defensive": 1.0 - equity_weight})
    proxy_returns = (base_weights * r).sum(axis=1)
    forecast_vol = proxy_returns.shift(lag).rolling(lookback, min_periods=min_periods).std(ddof=1) * np.sqrt(252.0)
    scale = (target_vol / forecast_vol.replace(0.0, np.nan)).clip(lower=0.0, upper=1.0).fillna(1.0)
    weights = base_weights.mul(scale, axis=0)
    if (weights.sum(axis=1) > 1.0 + 1e-10).any():
        raise ValueError("Combined leverage violation")
    return weights, forecast_vol, scale


def legacy_combine(equity_returns, defensive_returns, target=0.08, lookback=63) -> pd.Series:
    """Uncosted V7 combination, matching src.event_alpha_v7.allocate.combine_equal_risk."""
    both = pd.concat([equity_returns.rename("l"), defensive_returns.rename("r")], axis=1).fillna(0.0)
    vol_l = both["l"].shift(1).rolling(lookback, min_periods=20).std()
    vol_r = both["r"].shift(1).rolling(lookback, min_periods=20).std()
    inv_l = 1.0 / vol_l.replace(0.0, np.nan)
    inv_r = 1.0 / vol_r.replace(0.0, np.nan)
    w_l = (inv_l / (inv_l + inv_r)).fillna(0.5)
    raw = w_l * both["l"] + (1.0 - w_l) * both["r"]
    forecast = raw.shift(1).rolling(lookback, min_periods=20).std() * np.sqrt(252.0)
    scale = (target / forecast).clip(upper=1.0).fillna(1.0)
    return raw * scale


def legacy_overlay_weights(equity_returns, defensive_returns, lookback=63, target=0.08) -> pd.DataFrame:
    both = pd.concat([equity_returns.rename("equity"), defensive_returns.rename("defensive")], axis=1).fillna(0.0)
    vol = both.shift(1).rolling(lookback, min_periods=20).std()
    inv = 1.0 / vol.replace(0.0, np.nan)
    w_eq = (inv["equity"] / (inv["equity"] + inv["defensive"])).fillna(0.5)
    raw = w_eq * both["equity"] + (1.0 - w_eq) * both["defensive"]
    forecast = raw.shift(1).rolling(lookback, min_periods=20).std() * np.sqrt(252.0)
    scale = (target / forecast).clip(upper=1.0).fillna(1.0)
    return pd.DataFrame({"equity": w_eq * scale, "defensive": (1.0 - w_eq) * scale})


def apply_legacy_mix_costs(component_combo: pd.Series, weights: pd.DataFrame, equity_bps=15.0, defensive_bps=5.0) -> pd.Series:
    """Charge mix turnover on already-net sleeve returns. First day assumes zero starting weights."""
    prev = weights.shift(1).fillna(0.0)
    turnover_eq = (weights["equity"] - prev["equity"]).abs()
    turnover_def = (weights["defensive"] - prev["defensive"]).abs()
    cost = turnover_eq * (equity_bps / 10_000.0) + turnover_def * (defensive_bps / 10_000.0)
    return component_combo - cost
