"""Canonical V7.2 metrics, three-state gates, and paired bootstrap."""

from __future__ import annotations

import numpy as np
import pandas as pd


def annualized_sharpe(returns, periods=252):
    r = pd.Series(returns, dtype=float)
    if len(r) < 2:
        return np.nan
    if not np.isfinite(r.to_numpy()).all():
        raise ValueError("Invalid returns")
    sd = r.std(ddof=1)
    if sd <= 1e-12:
        return np.nan
    return float(np.sqrt(periods) * r.mean() / sd)


def comparable_sharpe(net_returns, risk_free):
    net = pd.Series(net_returns, dtype=float)
    rf = pd.Series(risk_free, dtype=float)
    if not net.index.equals(rf.index):
        raise ValueError("Risk-free calendar mismatch")
    if not np.isfinite(rf.to_numpy()).all():
        raise ValueError("Missing risk-free observations")
    excess = net - rf
    return {
        "net_sharpe": annualized_sharpe(net),
        "excess_sharpe": annualized_sharpe(excess),
        "annualized_net_mean": float(net.mean() * 252),
        "annualized_excess_mean": float(excess.mean() * 252),
        "annualized_volatility": float(net.std(ddof=1) * np.sqrt(252)),
    }


def maximum_drawdown(returns):
    r = pd.Series(returns, dtype=float)
    if not np.isfinite(r.to_numpy()).all():
        raise ValueError("Invalid return series")
    nav = (1.0 + r).cumprod()
    running_peak = nav.cummax().clip(lower=1.0)
    return float(nav.div(running_peak).sub(1.0).min())


def calculate_growth_rates(initial_nav, final_nav, start_date, end_date, session_count):
    if initial_nav <= 0 or final_nav <= 0:
        raise ValueError("Non-positive NAV")
    if session_count <= 0:
        raise ValueError("Invalid session count")
    start = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date)
    elapsed_days = (end - start).total_seconds() / 86400.0
    if elapsed_days <= 0:
        raise ValueError("Invalid elapsed time")
    growth = final_nav / initial_nav
    return {
        "session_cagr": float(growth ** (252.0 / session_count) - 1.0),
        "calendar_cagr": float(growth ** (365.2425 / elapsed_days) - 1.0),
    }


def performance_metrics(net_returns, risk_free_returns=None, start_nav=1.0):
    r = pd.Series(net_returns, dtype=float)
    if len(r) < 2:
        raise ValueError("Insufficient observations")
    if not np.isfinite(r.to_numpy()).all():
        raise ValueError("Non-finite returns")
    if (r <= -1.0).any():
        raise ValueError("Portfolio insolvency")
    nav = start_nav * (1.0 + r).cumprod()
    growth = calculate_growth_rates(start_nav, float(nav.iloc[-1]), r.index[0], r.index[-1], len(r))
    vol = float(r.std(ddof=1) * np.sqrt(252.0))
    max_dd = maximum_drawdown(r)
    downside = r[r < 0]
    sortino = np.nan
    if len(downside) > 1 and float(downside.std(ddof=1)) > 1e-12:
        sortino = float(np.sqrt(252.0) * r.mean() / downside.std(ddof=1))
    result = {
        "net_sharpe": annualized_sharpe(r),
        "session_cagr": growth["session_cagr"],
        "cagr": growth["session_cagr"],
        "calendar_cagr": growth["calendar_cagr"],
        "annual_vol": vol,
        "max_drawdown": max_dd,
        "ending_nav_multiple": float(nav.iloc[-1] / start_nav),
        "calmar": float(growth["session_cagr"] / abs(max_dd)) if max_dd < 0 else np.nan,
        "sortino": sortino,
        "positive_day_share": float(r.gt(0).mean()),
        "excess_sharpe": np.nan,
    }
    if risk_free_returns is None:
        result["excess_sharpe"] = np.nan
        result["excess_status"] = "UNAVAILABLE"
    else:
        compared = comparable_sharpe(r, risk_free_returns)
        result["excess_sharpe"] = compared["excess_sharpe"]
        result["excess_status"] = "OK"
        result["annualized_excess_mean"] = compared["annualized_excess_mean"]
    return result


def positive_gate(value):
    if value is None:
        return "UNAVAILABLE"
    if not np.isfinite(value):
        return "UNAVAILABLE"
    return "PASS" if value > 0 else "FAIL"


def evaluate_frozen_gates(metrics):
    checks = {
        "net_sharpe": (metrics.get("net_sharpe"), 1.50),
        "cagr": (metrics.get("session_cagr", metrics.get("cagr")), 0.10),
        "frequency": (metrics.get("entries_per_week"), 1.50),
    }
    results = {}
    for key, (value, threshold) in checks.items():
        if value is None or not np.isfinite(value):
            results[key] = "UNAVAILABLE"
        else:
            results[key] = "PASS" if value >= threshold else "FAIL"
    dd = metrics.get("max_drawdown")
    if dd is None or not np.isfinite(dd):
        results["drawdown"] = "UNAVAILABLE"
    else:
        results["drawdown"] = "PASS" if -0.15 <= dd <= 0 else "FAIL"
    results["expectancy"] = positive_gate(metrics.get("event_expectancy"))
    results["stress"] = positive_gate(metrics.get("stress_sharpe"))
    if "FAIL" in results.values():
        verdict = "FAIL"
    elif "UNAVAILABLE" in results.values():
        verdict = "INCOMPLETE"
    else:
        verdict = "PASS"
    entries = metrics.get("funded_entries")
    weeks = metrics.get("weeks")
    if entries is None or weeks is None or weeks <= 0:
        results["frequency_band"] = "UNAVAILABLE"
    else:
        results["frequency_band"] = "PASS" if 3 * weeks <= 2 * entries <= 4 * weeks else "FAIL"
    return results, verdict


def paired_metric_bootstrap(candidate, benchmark, metric="sharpe", block_length=20, draws=5000, seed=42):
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

    def _metric(arr):
        series = pd.Series(arr)
        if metric == "sharpe":
            return annualized_sharpe(series)
        if metric == "cagr":
            return float((1.0 + series).prod() ** (252.0 / len(series)) - 1.0)
        if metric == "drawdown":
            return maximum_drawdown(series)
        raise ValueError(metric)

    differences = []
    for _ in range(draws):
        starts = rng.integers(0, n, size=blocks_needed)
        indices = ((starts[:, None] + offsets) % n).ravel()[:n]
        mx = _metric(x[indices])
        my = _metric(y[indices])
        if np.isfinite(mx) and np.isfinite(my):
            differences.append(mx - my)
    if len(differences) < 0.95 * draws:
        raise ValueError("Too many degenerate bootstrap samples")
    d = np.asarray(differences)
    observed = _metric(x) - _metric(y)
    return {
        "metric": metric,
        "observed_difference": float(observed),
        "ci_low": float(np.quantile(d, 0.025)),
        "ci_high": float(np.quantile(d, 0.975)),
        "bootstrap_positive_share": float((d > 0).mean()),
        "valid_draws": int(len(d)),
        "path_dependent": metric == "drawdown",
    }
