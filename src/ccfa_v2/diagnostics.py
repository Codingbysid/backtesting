"""Summary stats for a settled daily net-return path. Flat days stay in the Sharpe."""

from __future__ import annotations

import numpy as np
import pandas as pd


def summarize(path: pd.DataFrame) -> dict[str, float]:
    net = path["net_return"]
    equity = path["equity"]
    n = len(net)
    std = float(net.std(ddof=1)) if n > 1 else 0.0
    sharpe = float(net.mean() / std * np.sqrt(252)) if std > 0 else 0.0
    downside = net.where(net < 0, 0.0)
    down_std = float(downside.std(ddof=1)) if n > 1 else 0.0
    sortino = float(net.mean() / down_std * np.sqrt(252)) if down_std > 0 else 0.0
    years = n / 252.0
    cagr = float(equity.iloc[-1] ** (1.0 / years) - 1.0) if years > 0 and equity.iloc[-1] > 0 else 0.0
    max_dd = float(path["drawdown"].min()) if n else 0.0
    calmar = float(cagr / abs(max_dd)) if max_dd < 0 else 0.0
    span_days = max((path.index[-1] - path.index[0]).days, 1)
    weeks = span_days / 7.0
    entries = int(path["entry_from_flat"].sum())
    gross_pos = float(net[net > 0].sum())
    gross_neg = float(-net[net < 0].sum())
    profit_factor = gross_pos / gross_neg if gross_neg > 0 else 0.0
    episodes = _episode_nets(path)
    expectancy = float(np.mean(episodes)) if episodes else 0.0
    return {
        "sharpe_net": sharpe,
        "sharpe_gross": _sharpe(path["gross_return"]),
        "sortino": sortino,
        "cagr": cagr,
        "max_drawdown": max_dd,
        "calmar": calmar,
        "entries": entries,
        "entries_per_week": entries / weeks,
        "expectancy": expectancy,
        "profit_factor": profit_factor,
        "annual_turnover": float(path["turnover"].mean() * 252),
        "annual_cost": float(path["cost"].mean() * 252),
        "weeks_flat_share": _flat_week_share(path),
    }


def _sharpe(series: pd.Series) -> float:
    std = float(series.std(ddof=1)) if len(series) > 1 else 0.0
    if std == 0:
        return 0.0
    return float(series.mean() / std * np.sqrt(252))


def _episode_nets(path: pd.DataFrame) -> list[float]:
    nets = []
    bucket = 0.0
    open_trade = False
    for exposed, net in zip(path["exposure"] > 0, path["net_return"]):
        if exposed:
            bucket += float(net)
            open_trade = True
        elif open_trade:
            nets.append(bucket)
            bucket = 0.0
            open_trade = False
    if open_trade:
        nets.append(bucket)
    return nets


def _flat_week_share(path: pd.DataFrame) -> float:
    weekly = path["entry_from_flat"].groupby(pd.Grouper(freq="W-FRI")).sum()
    if weekly.empty:
        return 1.0
    return float((weekly == 0).mean())


def walk_forward(path: pd.DataFrame, n_folds: int = 4, embargo: int = 2) -> pd.DataFrame:
    """Split the settled path into chronological folds. Each fold starts flat in the stats."""
    n = len(path)
    if n < n_folds * 20:
        return pd.DataFrame()
    edges = np.linspace(0, n, n_folds + 1, dtype=int)
    rows = []
    for i in range(n_folds):
        start = edges[i] + (embargo if i else 0)
        stop = edges[i + 1]
        if stop - start < 10:
            continue
        chunk = path.iloc[start:stop]
        # Restart the equity math on the fold's own net returns.
        equity = (1.0 + chunk["net_return"]).cumprod()
        peak = equity.cummax().clip(lower=1.0)
        folded = chunk.copy()
        folded["equity"] = equity
        folded["drawdown"] = equity / peak - 1.0
        stats = summarize(folded)
        stats["fold"] = i + 1
        stats["start"] = str(chunk.index[0].date())
        stats["end"] = str(chunk.index[-1].date())
        rows.append(stats)
    return pd.DataFrame(rows)
