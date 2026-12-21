"""Lagged instrument covariance. Missing history stays missing."""

from __future__ import annotations

import numpy as np
import pandas as pd


def completed_return_window(returns: pd.DataFrame, session_index: int, lookback: int = 126) -> pd.DataFrame:
    """Returns known before the execution open.

    A return labeled t is the open-to-open move ending at the next open.
    At session i the last excluded label is i-1's unfinished successor convention
    used by the frozen V8 idle path: history stops before label i-1.
    """
    stop = max(session_index - 1, 0)
    start = max(stop - lookback, 0)
    return returns.iloc[start:stop]


def regularized_covariance(
    history: pd.DataFrame,
    columns: list[str],
    min_periods: int = 63,
    shrinkage: float = 0.25,
):
    if not columns:
        return None
    frame = history.reindex(columns=columns)
    usable = []
    for column in columns:
        series = frame[column]
        finite = int(np.isfinite(series.to_numpy(dtype=float)).sum())
        if finite >= min_periods:
            usable.append(column)
    if len(usable) != len(columns):
        return None
    clean = frame[usable].dropna(how="any")
    if len(clean) < min_periods:
        return None
    if not np.isfinite(clean.to_numpy(dtype=float)).all():
        return None
    covariance = clean.cov().to_numpy(dtype=float) * 252.0
    if covariance.shape != (len(usable), len(usable)) or not np.isfinite(covariance).all():
        return None
    diagonal = np.diag(np.diag(covariance))
    shrunk = (1.0 - shrinkage) * covariance + shrinkage * diagonal
    shrunk = (shrunk + shrunk.T) / 2.0
    if np.linalg.eigvalsh(shrunk).min() < -1e-8:
        return None
    return shrunk


def forecast_volatility(weights, covariance) -> float:
    w = np.asarray(weights, dtype=float)
    cov = np.asarray(covariance, dtype=float)
    return float(np.sqrt(max(float(w @ cov @ w), 0.0)))
