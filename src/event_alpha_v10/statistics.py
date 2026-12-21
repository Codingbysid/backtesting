"""Canonical statistical diagnostics, rolling windows, bootstrap, and DSR sensitivity."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha.validation import deflated_sharpe_ratio
from src.event_alpha_v72.validation import annualized_sharpe, maximum_drawdown
from src.event_alpha_v9.run import capm, drawdown_stats, paired_bootstrap


def extended_return_metrics(net: pd.Series, risk_free: pd.Series, spy: pd.Series) -> dict:
    """Compute all Section 4 required rolling, stress-year, and risk-adjusted metrics."""
    r = net.astype(float)
    rf = risk_free.reindex(r.index).fillna(0.0).astype(float)
    yr_rets = (1.0 + r).groupby(r.index.year).prod() - 1.0
    best_yr = int(yr_rets.idxmax()) if not yr_rets.empty else 0
    worst_yr = int(yr_rets.idxmin()) if not yr_rets.empty else 0

    ex_best_yr = r.loc[r.index.year != best_yr] if best_yr else r
    roll_12 = (1.0 + r).rolling(252).apply(np.prod, raw=True) - 1.0
    roll_36_sr = (r.rolling(756).mean() / r.rolling(756).std(ddof=1)) * np.sqrt(252.0)

    cm = capm(r, spy.reindex(r.index))
    dd = drawdown_stats(r)

    def _yr_val(yr: int) -> float:
        return float(yr_rets.loc[yr]) if yr in yr_rets.index else np.nan

    # Negative SPY months
    spy_m = (1.0 + spy.reindex(r.index).fillna(0.0)).groupby(r.index.to_period("M")).prod() - 1.0
    r_m = (1.0 + r).groupby(r.index.to_period("M")).prod() - 1.0
    neg_spy_mask = spy_m < 0.0
    neg_spy_mean = float(r_m.loc[neg_spy_mask].mean()) if neg_spy_mask.any() else np.nan

    return {
        "spy_beta": cm["beta"],
        "spy_alpha_ann": cm["alpha_ann"],
        "worst_rolling_12m": float(roll_12.min()) if roll_12.notna().any() else np.nan,
        "worst_rolling_36m_sr": float(roll_36_sr.min()) if roll_36_sr.notna().any() else np.nan,
        "profitable_years": int((yr_rets > 0.0).sum()),
        "total_years": int(len(yr_rets)),
        "years_above_10pct": int((yr_rets >= 0.10).sum()),
        "best_year": best_yr,
        "best_year_ret": float(yr_rets.max()) if not yr_rets.empty else np.nan,
        "worst_year": worst_yr,
        "worst_year_ret": float(yr_rets.min()) if not yr_rets.empty else np.nan,
        "ex_best_year_sr": annualized_sharpe(ex_best_yr) if len(ex_best_yr) > 2 else np.nan,
        "stress_2018_ret": _yr_val(2018),
        "stress_2020_ret": _yr_val(2020),
        "stress_2022_ret": _yr_val(2022),
        "neg_spy_month_mean": neg_spy_mean,
        "recent_2025_2026_sr": annualized_sharpe(r.loc[r.index >= pd.Timestamp("2025-01-01")]) if (r.index >= pd.Timestamp("2025-01-01")).sum() > 10 else np.nan,
        **dd,
    }


def paired_bootstrap_suite(
    candidate: pd.Series,
    benchmark: pd.Series,
    risk_free: pd.Series,
    blocks: tuple[int, ...] = (20, 60),
    draws: int = 5000,
    seed: int = 42,
) -> list[dict]:
    """Run paired circular block bootstrap across Sharpe, excess Sharpe, CAGR, and max DD."""
    rows = []
    for block in blocks:
        for metric in ("sharpe", "excess_sharpe", "cagr", "drawdown"):
            res = paired_bootstrap(candidate, benchmark, risk_free, metric, block=block, draws=draws, seed=seed)
            res["block"] = int(block)
            rows.append(res)
    return rows


def dsr_sensitivity_table(returns_by_book: dict[str, pd.Series], trial_counts: tuple[int, ...] = (14, 50, 78, 100, 150)) -> pd.DataFrame:
    """Compute Deflated Sharpe Ratio sensitivity across plausible cumulative trial counts."""
    rows = []
    for book_id, s in returns_by_book.items():
        if float(s.std(ddof=1)) <= 1e-12:
            rows.append({"book": book_id, "ann_sharpe": 0.0, **{f"dsr_n{k}": 0.0 for k in trial_counts}})
            continue
        row = {"book": book_id}
        for k in trial_counts:
            out = deflated_sharpe_ratio(s, n_trials=k)
            row["ann_sharpe"] = out["ann_sharpe"]
            row[f"dsr_n{k}"] = out["dsr"]
            row[f"sr0_n{k}"] = out["expected_max_sr"]
        rows.append(row)
    return pd.DataFrame(rows)


def ex_best_five_trades_sharpe(daily_net: pd.Series, trades: pd.DataFrame, opens: pd.DataFrame) -> float:
    """Conservative approximation deducting the top-5 equity trades' realized P&L contribution."""
    if trades is None or trades.empty or "net_pnl" not in trades.columns or "exit_date" not in trades.columns:
        return annualized_sharpe(daily_net)
    adj = daily_net.copy()
    top5 = trades.sort_values("net_pnl", ascending=False).head(5)
    del opens
    for row in top5.itertuples(index=False):
        ex = pd.Timestamp(row.exit_date)
        if ex in adj.index:
            adj.loc[ex] = adj.loc[ex] - float(row.net_pnl) / 100_000.0
    return annualized_sharpe(adj)
