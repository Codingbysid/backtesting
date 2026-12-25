"""Forward paper metrics. Insufficient history is reported explicitly."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha_v72.validation import annualized_sharpe, maximum_drawdown, performance_metrics

MIN_SHARPE_OBS = 63


def insufficient(value, n, minimum=MIN_SHARPE_OBS):
    if n < minimum or value is None or (isinstance(value, float) and not np.isfinite(value)):
        return "INSUFFICIENT_HISTORY"
    return value


def forward_metrics(nav_frame: pd.DataFrame, risk_free: pd.Series | None = None, funded_entries=0, weeks=0):
    if nav_frame is None or nav_frame.empty:
        return {
            "n": 0,
            "nav": 100_000.0,
            "total_return": 0.0,
            "daily_pnl": 0.0,
            "net_sharpe": "INSUFFICIENT_HISTORY",
            "excess_sharpe": "INSUFFICIENT_HISTORY",
            "annualized_return": "INSUFFICIENT_HISTORY",
            "max_drawdown": 0.0,
            "current_drawdown": 0.0,
            "annual_vol": "INSUFFICIENT_HISTORY",
            "entries_per_week": "INSUFFICIENT_HISTORY" if weeks <= 0 else float(funded_entries) / float(weeks),
        }
    nav = nav_frame["closing_nav"].astype(float)
    rets = nav_frame["net_return"].astype(float)
    peak = pd.concat([pd.Series([100_000.0]), nav], ignore_index=True).cummax()
    path = pd.concat([pd.Series([100_000.0]), nav], ignore_index=True)
    dd = path / peak - 1.0
    n = int(len(rets))
    result = {
        "n": n,
        "nav": float(nav.iloc[-1]),
        "total_return": float(nav.iloc[-1] / 100_000.0 - 1.0),
        "daily_pnl": float(nav.iloc[-1] - (nav.iloc[-2] if n > 1 else 100_000.0)),
        "max_drawdown": float(dd.min()),
        "current_drawdown": float(dd.iloc[-1]),
        "entries_per_week": "INSUFFICIENT_HISTORY" if weeks <= 0 else float(funded_entries) / float(weeks),
    }
    if n < 2:
        result.update(
            {
                "net_sharpe": "INSUFFICIENT_HISTORY",
                "excess_sharpe": "INSUFFICIENT_HISTORY",
                "annualized_return": "INSUFFICIENT_HISTORY",
                "annual_vol": "INSUFFICIENT_HISTORY",
            }
        )
        return result
    try:
        scored = performance_metrics(rets, None if risk_free is None else risk_free.reindex(rets.index), start_nav=100_000.0)
        result["net_sharpe"] = insufficient(scored["net_sharpe"], n)
        result["excess_sharpe"] = insufficient(scored["excess_sharpe"], n) if risk_free is not None else "INSUFFICIENT_HISTORY"
        result["annualized_return"] = insufficient(scored["session_cagr"], n)
        result["annual_vol"] = insufficient(scored["annual_vol"], n)
    except Exception:
        result["net_sharpe"] = "INSUFFICIENT_HISTORY"
        result["excess_sharpe"] = "INSUFFICIENT_HISTORY"
        result["annualized_return"] = "INSUFFICIENT_HISTORY"
        result["annual_vol"] = "INSUFFICIENT_HISTORY"
    return result


def rolling_sharpe(returns, window=63):
    r = pd.Series(returns, dtype=float)
    out = []
    for i in range(len(r)):
        if i + 1 < window:
            out.append(np.nan)
        else:
            out.append(annualized_sharpe(r.iloc[i + 1 - window : i + 1]))
    return pd.Series(out, index=r.index)
