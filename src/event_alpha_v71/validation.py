"""Canonical metrics, gates, and paired bootstrap."""

from __future__ import annotations

import numpy as np
import pandas as pd


def annualized_sharpe(returns, periods=252):
    r = pd.Series(returns).astype(float)
    if not np.isfinite(r.to_numpy()).all():
        raise ValueError("Invalid return series")
    if len(r) < 2:
        return np.nan
    sigma = r.std(ddof=1)
    if sigma <= 1e-12:
        return np.nan
    return float(np.sqrt(periods) * r.mean() / sigma)


def maximum_drawdown(returns):
    r = pd.Series(returns).astype(float)
    if not np.isfinite(r.to_numpy()).all():
        raise ValueError("Invalid return series")
    nav = (1.0 + r).cumprod()
    running_peak = nav.cummax().clip(lower=1.0)
    drawdown = nav.div(running_peak).sub(1.0)
    return float(drawdown.min())


def performance_metrics(net_returns, risk_free_returns=None):
    r = pd.Series(net_returns).astype(float)
    if len(r) < 2:
        raise ValueError("Insufficient observations")
    if not np.isfinite(r.to_numpy()).all():
        raise ValueError("Non-finite returns")
    if (r <= -1.0).any():
        raise ValueError("Portfolio insolvency")
    nav = (1.0 + r).cumprod()
    cagr = np.expm1(np.log1p(r).sum() * 252.0 / len(r))
    vol = r.std(ddof=1) * np.sqrt(252.0)
    max_dd = maximum_drawdown(r)
    downside = r[r < 0]
    sortino = np.nan
    if len(downside) > 1 and float(downside.std(ddof=1)) > 1e-12:
        sortino = float(np.sqrt(252.0) * r.mean() / downside.std(ddof=1))
    years = len(r) / 252.0
    calendar_cagr = float(nav.iloc[-1] ** (1.0 / years) - 1.0) if years > 0 and nav.iloc[-1] > 0 else np.nan
    result = {
        "net_sharpe": annualized_sharpe(r),
        "cagr": float(cagr),
        "calendar_cagr": calendar_cagr,
        "annual_vol": float(vol),
        "max_drawdown": max_dd,
        "ending_nav_multiple": float(nav.iloc[-1]),
        "calmar": float(cagr / abs(max_dd)) if max_dd < 0 else np.nan,
        "sortino": sortino,
        "positive_day_share": float(r.gt(0).mean()),
    }
    if risk_free_returns is not None:
        rf = pd.Series(risk_free_returns).reindex(r.index)
        if rf.isna().any():
            raise ValueError("Incomplete risk-free history")
        result["excess_sharpe"] = annualized_sharpe(r - rf)
    return result


def frequency_gates(entries: int, weeks: int) -> dict:
    band = weeks > 0 and 3 * weeks <= 2 * entries <= 4 * weeks
    minimum = weeks > 0 and 2 * entries >= 3 * weeks
    return {"in_band": bool(band), "minimum_met": bool(minimum)}


def performance_gates(metrics: dict, entries: int, weeks: int, expectancy, stress_sr: float) -> dict:
    freq = frequency_gates(entries, weeks)
    exp_ok = expectancy is not None and np.isfinite(expectancy) and expectancy > 0
    perf = (
        metrics["net_sharpe"] >= 1.50
        and metrics["cagr"] >= 0.10
        and -0.15 <= metrics["max_drawdown"] <= 0
        and exp_ok
        and stress_sr > 0
    )
    return {
        **freq,
        "return_15": metrics["cagr"] >= 0.15,
        "all_strict": bool(freq["in_band"] and perf),
        "all_minimum": bool(freq["minimum_met"] and perf),
    }


def paired_sharpe_bootstrap(candidate, benchmark, block_length=20, draws=5000, seed=42):
    if not candidate.index.equals(benchmark.index):
        raise ValueError("Mismatched calendars")
    x = candidate.to_numpy(dtype=float)
    y = benchmark.to_numpy(dtype=float)
    if not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ValueError("Invalid return series")
    n = len(x)
    if n < block_length:
        raise ValueError("Insufficient observations")
    rng = np.random.default_rng(seed)
    blocks_needed = int(np.ceil(n / block_length))
    offsets = np.arange(block_length)
    differences = []
    for _ in range(draws):
        starts = rng.integers(0, n, size=blocks_needed)
        indices = ((starts[:, None] + offsets) % n).ravel()[:n]
        sx = annualized_sharpe(x[indices])
        sy = annualized_sharpe(y[indices])
        if np.isfinite(sx) and np.isfinite(sy):
            differences.append(sx - sy)
    if len(differences) < 0.95 * draws:
        raise ValueError("Too many degenerate bootstrap samples")
    d = np.asarray(differences)
    return {
        "observed_difference": float(annualized_sharpe(x) - annualized_sharpe(y)),
        "ci_low": float(np.quantile(d, 0.025)),
        "ci_high": float(np.quantile(d, 0.975)),
        "bootstrap_positive_share": float((d > 0).mean()),
        "valid_draws": int(len(d)),
    }
