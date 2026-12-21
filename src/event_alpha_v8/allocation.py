"""Regularized minimum-variance allocation and idle-capital deployment."""

from __future__ import annotations

import numpy as np
import pandas as pd


def regularized_two_asset_allocation(
    completed_returns,
    target_vol=0.08,
    lookback=126,
    min_periods=63,
    shrinkage=0.25,
    min_weight=0.20,
    max_weight=0.80,
):
    columns = ["equity", "defensive"]
    history = completed_returns[columns].tail(lookback).dropna()
    if len(history) < min_periods:
        return None
    covariance = history.cov().to_numpy(dtype=float) * 252.0
    if not np.isfinite(covariance).all():
        raise ValueError("Invalid covariance")
    diagonal = np.diag(np.diag(covariance))
    covariance = (1.0 - shrinkage) * covariance + shrinkage * diagonal
    var_equity = covariance[0, 0]
    var_defensive = covariance[1, 1]
    cross = covariance[0, 1]
    denominator = var_equity + var_defensive - 2.0 * cross
    if denominator <= 1e-12:
        equity_weight = 0.5
    else:
        equity_weight = (var_defensive - cross) / denominator
    equity_weight = float(np.clip(equity_weight, min_weight, max_weight))
    weights = np.array([equity_weight, 1.0 - equity_weight])
    forecast_variance = float(weights @ covariance @ weights)
    forecast_vol = np.sqrt(max(forecast_variance, 0.0))
    scale = min(1.0, target_vol / max(forecast_vol, 1e-12))
    applied = weights * scale
    return {
        "equity": float(applied[0]),
        "defensive": float(applied[1]),
        "cash": float(1.0 - applied.sum()),
        "forecast_vol": float(forecast_vol),
        "scale": float(scale),
    }


def minvar_allocation_path(equity_returns, defensive_returns, fallback: pd.DataFrame) -> pd.DataFrame:
    both = pd.concat({"equity": equity_returns, "defensive": defensive_returns}, axis=1)
    rows = []
    for i, dt in enumerate(both.index):
        # Returns labeled t complete at the next open. Use only returns completed before this execution.
        completed = both.iloc[: max(i - 1, 0)]
        result = regularized_two_asset_allocation(completed)
        if result is None:
            rows.append({"equity": float(fallback.loc[dt, "equity"]), "defensive": float(fallback.loc[dt, "defensive"])})
        else:
            rows.append({"equity": result["equity"], "defensive": result["defensive"]})
    return pd.DataFrame(rows, index=both.index)


def permitted_defensive_increment(
    current_weights,
    defensive_direction,
    annual_covariance,
    available_cash,
    target_vol=0.08,
    deployment_fraction=0.50,
):
    w = np.asarray(current_weights, dtype=float)
    d = np.asarray(defensive_direction, dtype=float)
    cov = np.asarray(annual_covariance, dtype=float)
    if cov.shape != (len(w), len(w)):
        raise ValueError("Covariance shape mismatch")
    if d.shape != w.shape:
        raise ValueError("Direction shape mismatch")
    if not np.isfinite(cov).all() or not np.isfinite(w).all() or not np.isfinite(d).all():
        raise ValueError("Non-finite allocation inputs")
    if (w < -1e-12).any() or (d < -1e-12).any():
        raise ValueError("Expected long-only weights")
    if d.sum() <= 1e-12 or available_cash <= 0:
        return 0.0
    cov = (cov + cov.T) / 2.0
    if np.linalg.eigvalsh(cov).min() < -1e-9:
        raise ValueError("Covariance is not PSD")
    d = d / d.sum()
    gross_headroom = max(0.0, 1.0 - float(w.sum()))
    maximum_increment = min(deployment_fraction * available_cash, gross_headroom)
    if maximum_increment <= 1e-12:
        return 0.0

    def forecast_risk(increment):
        proposed = w + increment * d
        variance = float(proposed @ cov @ proposed)
        return np.sqrt(max(variance, 0.0))

    if forecast_risk(0.0) > target_vol:
        return 0.0
    if forecast_risk(maximum_increment) <= target_vol:
        return float(maximum_increment)
    low = 0.0
    high = maximum_increment
    for _ in range(60):
        mid = 0.5 * (low + high)
        if forecast_risk(mid) <= target_vol:
            low = mid
        else:
            high = mid
    return float(low)


def idle_increment_path(allocation: pd.DataFrame, equity_returns, defensive_returns, cash_weight: pd.Series) -> pd.Series:
    both = pd.concat({"equity": equity_returns, "defensive": defensive_returns}, axis=1)
    out = []
    for i, dt in enumerate(both.index):
        completed = both.iloc[: max(i - 1, 0)].tail(126).dropna()
        if len(completed) < 63:
            out.append(0.0)
            continue
        cov = completed.cov().to_numpy(dtype=float) * 252.0
        cov = 0.75 * cov + 0.25 * np.diag(np.diag(cov))
        current = np.array([float(allocation.loc[dt, "equity"]), float(allocation.loc[dt, "defensive"])])
        direction = np.array([0.0, 1.0])
        available = float(cash_weight.loc[dt]) if dt in cash_weight.index else max(0.0, 1.0 - current.sum())
        out.append(permitted_defensive_increment(current, direction, cov, available))
    return pd.Series(out, index=both.index)
