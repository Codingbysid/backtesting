"""Summary stats, episode accounting, non-overlapping event selection, and purged walk-forward validation."""

from __future__ import annotations

from typing import Callable

import numpy as np
import pandas as pd


def _episode_records(path: pd.DataFrame) -> list[tuple[float, int, int, int]]:
    """
    Return (net_pnl, start_idx, end_idx_inclusive, holding_sessions) for each episode.

    Includes the first flat session's exit cost on normal exits. On terminal liquidation,
    the engine already charged the exit cost on the final settled session.
    """
    records: list[tuple[float, int, int, int]] = []
    active = False
    wealth = 1.0
    start_idx = 0
    holding = 0
    exposures = path["exposure"].to_numpy(dtype=float)
    nets = path["net_return"].to_numpy(dtype=float)

    for idx, (exp, net) in enumerate(zip(exposures, nets)):
        if exp > 0:
            if not active:
                active = True
                start_idx = idx
                wealth = 1.0
                holding = 0
            wealth *= 1.0 + float(net)
            holding += 1
        elif active:
            # Include the first flat day's exit cost.
            wealth *= 1.0 + float(net)
            records.append((wealth - 1.0, start_idx, idx, holding))
            wealth = 1.0
            active = False
            holding = 0

    if active:
        # Engine already charged terminal liquidation on the final settled session.
        records.append((wealth - 1.0, start_idx, len(exposures) - 1, holding))
    return records


def _episode_nets(path: pd.DataFrame) -> list[float]:
    return [rec[0] for rec in _episode_records(path)]


def _ex_best_metrics(path: pd.DataFrame, records: list[tuple[float, int, int, int]], k: int) -> tuple[float, float]:
    if len(records) <= k:
        return (0.0, 0.0) if records else (float("nan"), float("nan"))
    ranked = sorted(enumerate(records), key=lambda item: item[1][0], reverse=True)
    drop_indices = {idx for idx, _ in ranked[:k]}
    kept_nets = [rec[0] for idx, rec in enumerate(records) if idx not in drop_indices]
    net_series = path["net_return"].to_numpy(dtype=float, copy=True)
    for idx in drop_indices:
        _, start_idx, end_idx, _ = records[idx]
        net_series[start_idx : end_idx + 1] = 0.0
    ex_expectancy = float(np.mean(kept_nets)) if kept_nets else 0.0
    ex_sharpe = _sharpe(pd.Series(net_series, index=path.index))
    return ex_expectancy, ex_sharpe


def summarize(path: pd.DataFrame, ledger: pd.DataFrame | None = None) -> dict[str, float]:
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
    span_days = max((path.index[-1] - path.index[0]).days, 1) if n else 1
    weeks = span_days / 7.0
    entries = int(path["entry_from_flat"].sum())
    gross_pos = float(net[net > 0].sum())
    gross_neg = float(-net[net < 0].sum())
    profit_factor = gross_pos / gross_neg if gross_neg > 0 else 0.0

    records = _episode_records(path)
    episodes = [rec[0] for rec in records]
    if ledger is not None and not ledger.empty:
        episodes = ledger["net_pnl"].astype(float).tolist()
        avg_hold = float(ledger["holding_sessions"].mean())
        completed_episodes = int(len(ledger))
    else:
        avg_hold = float(np.mean([rec[3] for rec in records])) if records else 0.0
        completed_episodes = int(len(records))

    expectancy = float(np.mean(episodes)) if episodes else 0.0
    ex1_exp, ex1_sharpe = _ex_best_metrics(path, records, 1)
    ex3_exp, ex3_sharpe = _ex_best_metrics(path, records, 3)

    return {
        "sharpe_net": sharpe,
        "sharpe_gross": _sharpe(path["gross_return"]),
        "sortino": sortino,
        "cagr": cagr,
        "max_drawdown": max_dd,
        "calmar": calmar,
        "entries": entries,
        "completed_episodes": completed_episodes,
        "entries_per_week": entries / weeks,
        "expectancy": expectancy,
        "expectancy_ex_best1": ex1_exp,
        "expectancy_ex_best3": ex3_exp,
        "sharpe_ex_best1": ex1_sharpe,
        "sharpe_ex_best3": ex3_sharpe,
        "avg_holding_sessions": avg_hold,
        "pct_time_invested": float((path["exposure"] > 0).mean()) if n else 0.0,
        "profit_factor": profit_factor,
        "annual_turnover": float(path["turnover"].mean() * 252) if n else 0.0,
        "annual_cost": float(path["cost"].mean() * 252) if n else 0.0,
        "weeks_flat_share": _flat_week_share(path),
    }


def _sharpe(series: pd.Series) -> float:
    std = float(series.std(ddof=1)) if len(series) > 1 else 0.0
    if std == 0:
        return 0.0
    return float(series.mean() / std * np.sqrt(252))


def _flat_week_share(path: pd.DataFrame) -> float:
    if path.empty:
        return 1.0
    weekly = path["entry_from_flat"].groupby(pd.Grouper(freq="W-FRI")).sum()
    if weekly.empty:
        return 1.0
    return float((weekly == 0).mean())


def nonoverlapping_events(
    dates: pd.DatetimeIndex,
    sessions: pd.DatetimeIndex,
    horizon: int,
) -> pd.DatetimeIndex:
    """Select non-overlapping event dates by position in the exchange trading-session index."""
    if horizon < 1:
        raise ValueError("Invalid horizon")
    if not sessions.is_unique or not sessions.is_monotonic_increasing:
        raise ValueError("Invalid trading calendar")
    kept = []
    last_position = -horizon
    for date in pd.DatetimeIndex(dates).sort_values().unique():
        position = int(sessions.get_loc(date))
        if position + horizon + 1 >= len(sessions):
            continue
        if position - last_position >= horizon:
            kept.append(date)
            last_position = position
    return pd.DatetimeIndex(kept)


def horizon_book_returns(
    opens: pd.DataFrame,
    weights: dict[str, float],
    horizon: int,
) -> pd.Series:
    """
    Compute causal open[t+1+horizon]/open[t+1] - 1 book gross returns.

    Rows where any active ticker has a missing or non-finite future open return NaN
    instead of silently summing to 0.0.
    """
    if horizon < 1:
        raise ValueError("Invalid horizon")
    active = {t: float(w) for t, w in weights.items() if abs(float(w)) > 0.0}
    if not active:
        return pd.Series(np.nan, index=opens.index, dtype=float)
    cols = list(active.keys())
    fwd = opens.loc[:, cols].shift(-(1 + horizon)).div(opens.loc[:, cols].shift(-1)).sub(1.0)
    valid = np.isfinite(fwd.to_numpy()).all(axis=1)
    w_vec = pd.Series(active, dtype=float)
    gross = fwd.mul(w_vec, axis=1).sum(axis=1, min_count=len(cols))
    return gross.where(valid, np.nan)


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


def expanding_window_walk_forward(
    opens: pd.DataFrame,
    scores: pd.DataFrame,
    build_weights_fn: Callable[[pd.DataFrame, pd.DataFrame], dict[str, pd.DataFrame]],
    select_fn: Callable[[dict[str, dict], pd.DataFrame], str | list[str]],
    evaluate_fn: Callable[[pd.DataFrame, pd.DataFrame], pd.DataFrame],
    n_splits: int = 4,
    purge_bars: int = 10,
    embargo_bars: int = 2,
    min_train_bars: int = 180,
) -> pd.DataFrame:
    """
    Genuine expanding-window train-select-test validation with label purging.

    At each fold, candidate weights are built strictly on causal prefixes, `select_fn`
    inspects ONLY the purged training slice `[0 : test_start - purge_bars]`, and the
    selected candidate (or combined sleeves) is evaluated on the untouched test slice
    `[test_start : test_end]`.
    """
    n = len(opens)
    if n <= min_train_bars + n_splits * 20:
        raise ValueError(f"Insufficient sessions ({n}) for expanding-window CV")

    test_blocks = np.array_split(np.arange(min_train_bars, n), n_splits)
    rows: list[dict] = []

    for fold_idx, test_pos in enumerate(test_blocks, start=1):
        test_start_pos = int(test_pos[0]) + (embargo_bars if fold_idx > 1 else 0)
        test_end_pos = int(test_pos[-1]) + 1
        train_end_pos = test_start_pos - purge_bars
        if train_end_pos < 60 or test_end_pos - test_start_pos < 15:
            continue

        train_opens = opens.iloc[:train_end_pos]
        train_scores = scores.reindex(train_opens.index)
        train_candidates = build_weights_fn(train_scores, train_opens)

        train_stats: dict[str, dict] = {}
        for name, w in train_candidates.items():
            tr_path = evaluate_fn(w, train_opens)
            train_stats[name] = summarize(tr_path)

        chosen = select_fn(train_stats, train_opens)

        prefix_opens = opens.iloc[:test_end_pos]
        prefix_scores = scores.reindex(prefix_opens.index)
        prefix_candidates = build_weights_fn(prefix_scores, prefix_opens)

        if isinstance(chosen, list):
            if chosen:
                from src.ccfa_v2.portfolio import combine_sleeves
                test_weights = combine_sleeves([prefix_candidates[c] for c in chosen])
            else:
                first = next(iter(prefix_candidates.values()))
                test_weights = first * 0.0
            chosen_label = ",".join(chosen) if chosen else "NONE"
        else:
            test_weights = prefix_candidates[chosen]
            chosen_label = str(chosen)

        # Evaluate strictly on the test window (starting flat at test_start_pos).
        test_opens = opens.iloc[test_start_pos:test_end_pos]
        test_w_slice = test_weights.reindex(test_opens.index).fillna(0.0)
        test_path = evaluate_fn(test_w_slice, test_opens)
        stats = summarize(test_path)
        stats["fold"] = fold_idx
        stats["train_start"] = str(train_opens.index[0].date())
        stats["train_end"] = str(train_opens.index[-1].date())
        stats["test_start"] = str(test_opens.index[0].date())
        stats["test_end"] = str(test_opens.index[-1].date())
        stats["n_train"] = int(len(train_opens))
        stats["n_test"] = int(len(test_opens))
        stats["selected"] = chosen_label
        rows.append(stats)

    return pd.DataFrame(rows)
