"""Risk-constrained defensive deployment on a common instrument basis."""

from __future__ import annotations

import numpy as np


def risk_constrained_overlay(
    current_weights,
    defensive_direction,
    annual_covariance,
    deployable_cash,
    deployment_fraction,
    target_vol=0.08,
):
    w = np.asarray(current_weights, dtype=float)
    d = np.asarray(defensive_direction, dtype=float)
    cov = np.asarray(annual_covariance, dtype=float)

    if cov.shape != (len(w), len(w)):
        raise ValueError("Invalid covariance dimensions")

    if d.shape != w.shape:
        raise ValueError("Direction shape mismatch")

    if not np.isfinite(w).all():
        raise ValueError("Invalid portfolio weights")

    if not np.isfinite(d).all():
        raise ValueError("Invalid defensive weights")

    if not np.isfinite(cov).all():
        raise ValueError("Invalid covariance")

    if not 0 <= deployment_fraction <= 1:
        raise ValueError("Invalid deployment fraction")

    if not 0 <= deployable_cash <= 1:
        raise ValueError("Invalid available cash")

    if (w < -1e-10).any() or (d < -1e-10).any():
        raise ValueError("Negative exposure")

    if w.sum() > 1.0 + 1e-8:
        raise ValueError("Starting leverage violation")

    if d.sum() <= 1e-12:
        return 0.0

    cov = (cov + cov.T) / 2.0

    if np.linalg.eigvalsh(cov).min() < -1e-9:
        raise ValueError("Invalid covariance matrix")

    d = d / d.sum()

    maximum = min(
        deployable_cash * deployment_fraction,
        max(0.0, 1.0 - w.sum()),
    )

    if maximum <= 1e-12:
        return 0.0

    def variance(increment):
        proposed = w + increment * d
        return float(proposed @ cov @ proposed)

    budget = target_vol ** 2

    if variance(0.0) > budget:
        return 0.0

    if variance(maximum) <= budget:
        return float(maximum)

    low = 0.0
    high = maximum

    for _ in range(60):
        middle = 0.5 * (low + high)

        if variance(middle) <= budget:
            low = middle
        else:
            high = middle

    return float(low)


def reduce_to_volatility_target(weights, annual_covariance, target_vol=0.08):
    w = np.asarray(weights, dtype=float)
    cov = np.asarray(annual_covariance, dtype=float)
    if cov.shape != (len(w), len(w)):
        raise ValueError("Invalid covariance dimensions")
    variance = float(w @ cov @ w)
    vol = float(np.sqrt(max(variance, 0.0)))
    if vol <= target_vol or vol <= 1e-12:
        return w, 1.0, vol
    scale = target_vol / vol
    return w * scale, float(scale), vol
