"""Phase 6 robustness diagnostics and Phase 7 target-gate evaluation."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.backtest.diagnostics import OverfittingDiagnostics
from src.ccfa_v2.diagnostics import summarize
from src.ccfa_v2.execution import build_trade_ledger, count_portfolio_events, evaluate_strategy
from src.config import BacktestConfig


def bootstrap_sharpe_ci(
    net_returns: pd.Series,
    block_len: int = 5,
    n_boot: int = 1000,
    seed: int = 42,
) -> tuple[float, float]:
    vals = pd.to_numeric(net_returns, errors="coerce").dropna().to_numpy(dtype=float)
    n = len(vals)
    if n < 20:
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    b = min(block_len, n)
    n_blocks = int(np.ceil(n / b))
    sharpes = np.empty(n_boot, dtype=float)
    sqrt252 = np.sqrt(252.0)
    for k in range(n_boot):
        starts = rng.integers(0, n, size=n_blocks)
        idx = np.concatenate([(np.arange(s, s + b) % n) for s in starts])[:n]
        sample = vals[idx]
        sd = float(np.std(sample, ddof=1))
        sharpes[k] = float(np.mean(sample) / sd * sqrt252) if sd > 0 else 0.0
    lo, hi = np.percentile(sharpes, [2.5, 97.5])
    return float(lo), float(hi)


def purged_expanding_folds_for_candidate(
    weights: pd.DataFrame,
    opens: pd.DataFrame,
    cost_bps: dict[str, float] | None = None,
    max_name: float = 0.50,
    borrow_bps_annual: float = 0.0,
    n_splits: int = 4,
    embargo_bars: int = 2,
    min_train_bars: int = 180,
) -> pd.DataFrame:
    """
    Evaluate a candidate across expanding-window chronological test folds with embargo.
    Each test fold starts flat in its own equity/Sharpe accounting.
    """
    n = len(opens)
    if n < min_train_bars + n_splits * 20:
        return pd.DataFrame()
    blocks = np.array_split(np.arange(min_train_bars, n), n_splits)
    rows = []
    for fold_idx, blk in enumerate(blocks, start=1):
        start = int(blk[0]) + (embargo_bars if fold_idx > 1 else 0)
        stop = int(blk[-1]) + 1
        if stop - start < 15:
            continue
        sub_opens = opens.iloc[start:stop]
        sub_w = weights.reindex(sub_opens.index).fillna(0.0)
        sub_path = evaluate_strategy(
            sub_w,
            sub_opens,
            cost_bps=cost_bps,
            max_name=max_name,
            borrow_bps_annual=borrow_bps_annual,
        )
        sub_ledger = build_trade_ledger(
            sub_w,
            sub_opens,
            path=sub_path,
            cost_bps=cost_bps,
            max_name=max_name,
            borrow_bps_annual=borrow_bps_annual,
        )
        st = summarize(sub_path, ledger=sub_ledger)
        st["fold"] = fold_idx
        st["start"] = str(sub_opens.index[0].date())
        st["end"] = str(sub_opens.index[-1].date())
        rows.append(st)
    return pd.DataFrame(rows)


def evaluate_candidate_full(
    name: str,
    family: str,
    weights: pd.DataFrame,
    opens: pd.DataFrame,
    prod_net_returns: pd.Series,
    cost_bps: dict[str, float] | None = None,
    max_name: float = 0.50,
    borrow_bps_annual: float = 0.0,
    signal_triggers: pd.Series | None = None,
    accepted_signals: pd.Series | None = None,
    independent_events_count: int | None = None,
) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    """Compute complete Phase 6 metrics for one candidate strategy."""
    path_1x = evaluate_strategy(
        weights, opens, cost_multiplier=1.0, cost_bps=cost_bps, max_name=max_name, borrow_bps_annual=borrow_bps_annual
    )
    ledger = build_trade_ledger(
        weights, opens, path=path_1x, cost_multiplier=1.0, cost_bps=cost_bps, max_name=max_name, borrow_bps_annual=borrow_bps_annual
    )
    stats = summarize(path_1x, ledger=ledger)
    ev_counts = count_portfolio_events(
        weights, path_1x, signal_triggers=signal_triggers, accepted_signals=accepted_signals, ledger=ledger
    )

    path_15 = evaluate_strategy(
        weights, opens, cost_multiplier=1.5, cost_bps=cost_bps, max_name=max_name, borrow_bps_annual=borrow_bps_annual
    )
    path_20 = evaluate_strategy(
        weights, opens, cost_multiplier=2.0, cost_bps=cost_bps, max_name=max_name, borrow_bps_annual=borrow_bps_annual
    )
    s15 = summarize(path_15)
    s20 = summarize(path_20)

    ci_lo, ci_hi = bootstrap_sharpe_ci(path_1x["net_return"], block_len=5, n_boot=1000, seed=42)
    folds = purged_expanding_folds_for_candidate(
        weights, opens, cost_bps=cost_bps, max_name=max_name, borrow_bps_annual=borrow_bps_annual
    )
    pos_folds = float((folds["sharpe_net"] > 0).mean()) if not folds.empty else float("nan")

    aligned_prod = prod_net_returns.reindex(path_1x.index).dropna()
    aligned_self = path_1x["net_return"].reindex(aligned_prod.index)
    corr_prod = float(aligned_self.corr(aligned_prod)) if len(aligned_prod) > 10 and aligned_self.std() > 0 else float("nan")

    span_days = max((path_1x.index[-1] - path_1x.index[0]).days, 1)
    weeks = span_days / 7.0
    ind_events = independent_events_count if independent_events_count is not None else stats["completed_episodes"]

    out = {
        "name": name,
        "family": family,
        "sharpe_gross": stats["sharpe_gross"],
        "sharpe_net": stats["sharpe_net"],
        "cagr": stats["cagr"],
        "max_drawdown": stats["max_drawdown"],
        "calmar": stats["calmar"],
        "entries_per_week": stats["entries_per_week"],
        "independent_events": int(ind_events),
        "independent_events_per_week": float(ind_events) / weeks,
        "annual_turnover": stats["annual_turnover"],
        "annual_cost": stats["annual_cost"],
        "expectancy": stats["expectancy"],
        "avg_holding_sessions": stats["avg_holding_sessions"],
        "pct_time_invested": stats["pct_time_invested"],
        "sharpe_1_5x": s15["sharpe_net"],
        "sharpe_2_0x": s20["sharpe_net"],
        "sharpe_ci95_low": ci_lo,
        "sharpe_ci95_high": ci_hi,
        "positive_folds": pos_folds,
        "corr_with_production": corr_prod,
        "sharpe_ex_best1": stats["sharpe_ex_best1"],
        "expectancy_ex_best1": stats["expectancy_ex_best1"],
        "sharpe_ex_best3": stats["sharpe_ex_best3"],
        "expectancy_ex_best3": stats["expectancy_ex_best3"],
        "completed_episodes": stats["completed_episodes"],
        "signal_triggers": ev_counts["signal_triggers"],
        "accepted_signals": ev_counts["accepted_signals"],
        "direction_changes": ev_counts["direction_changes"],
        "rebalances": ev_counts["rebalances"],
        "ticker_executions": ev_counts["ticker_executions"],
    }
    return out, path_1x, ledger


def add_deflated_sharpe_and_gates(df: pd.DataFrame, paths: dict[str, pd.DataFrame], n_trials: int) -> pd.DataFrame:
    """Attach DSR (charging n_trials) and evaluate all 6 predeclared V2.1 acceptance criteria."""
    diag = OverfittingDiagnostics(BacktestConfig(frequency="B", periods_per_year=252))
    dsrs = []
    for name in df["name"]:
        p = paths.get(name)
        if p is None or p["net_return"].std(ddof=1) == 0:
            dsrs.append(float("nan"))
        else:
            res = diag.deflated_sharpe_ratio(p["net_return"], n_trials=max(int(n_trials), 1))
            dsrs.append(float(res.deflated_sharpe_ratio))
    out = df.copy()
    out["deflated_sharpe"] = dsrs
    out["gate_sharpe_1_40"] = out["sharpe_net"] >= 1.40
    out["gate_max_dd_12pct"] = out["max_drawdown"] >= -0.12
    out["gate_pos_expectancy"] = out["expectancy"] > 0.0
    out["gate_pos_1_5x"] = out["sharpe_1_5x"] > 0.0
    out["gate_folds_75pct"] = out["positive_folds"] >= 0.75
    out["gate_ex_best3"] = (out["expectancy_ex_best1"] > 0.0) & (out["expectancy_ex_best3"] > 0.0) & (out["sharpe_ex_best3"] > 0.0)
    out["passes_all_targets"] = (
        out["gate_sharpe_1_40"]
        & out["gate_max_dd_12pct"]
        & out["gate_pos_expectancy"]
        & out["gate_pos_1_5x"]
        & out["gate_folds_75pct"]
        & out["gate_ex_best3"]
    )
    return out
