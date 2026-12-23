"""Corrected causal matched random controls (no future-return filtering, no self-matches)."""

from __future__ import annotations

import numpy as np
import pandas as pd


def eligible_control_pool(
    eligible_row,
    adv_row,
    sector_map,
    target_ticker,
    issuer_map=None,
):
    issuer_map = issuer_map or {}
    if target_ticker not in sector_map:
        return []
    sector = sector_map[target_ticker]
    if sector in (None, "Unknown", ""):
        return []
    target_issuer = issuer_map.get(target_ticker, target_ticker)

    pool = []
    for ticker in eligible_row.index:
        if ticker == target_ticker:
            continue
        if issuer_map.get(ticker, ticker) == target_issuer:
            continue
        if pd.isna(eligible_row[ticker]) or not bool(eligible_row[ticker]):
            continue
        if sector_map.get(ticker) != sector:
            continue
        adv = adv_row.get(ticker, np.nan)
        if not np.isfinite(adv) or adv <= 0:
            continue
        pool.append(ticker)

    target_adv = adv_row.get(target_ticker, np.nan)
    if not np.isfinite(target_adv):
        return []
    if len(pool) >= 4:
        median_adv = float(np.median([adv_row[t] for t in pool]))
        if target_adv >= median_adv:
            pool = [t for t in pool if adv_row[t] >= median_adv]
        else:
            pool = [t for t in pool if adv_row[t] < median_adv]
    return sorted(pool)


def prepare_control_draws(
    events,
    eligible,
    closes,
    volumes,
    sector_map,
    issuer_map=None,
    draws=500,
    seed=42,
):
    calendar = pd.DatetimeIndex(eligible.index)
    if not calendar.is_unique:
        raise ValueError("Duplicate calendar dates")
    if not calendar.is_monotonic_increasing:
        raise ValueError("Unsorted calendar")

    closes = closes.reindex(index=calendar, columns=eligible.columns)
    volumes = volumes.reindex(index=calendar, columns=eligible.columns)
    adv = (closes * volumes).shift(1).rolling(20, min_periods=10).mean()

    rng = np.random.default_rng(seed)
    records = []
    selections = []

    for row in events.itertuples(index=False):
        execution_date = pd.Timestamp(row.execution_date).normalize()
        if execution_date not in calendar:
            continue
        ticker = str(row.ticker)
        pool = eligible_control_pool(
            eligible.loc[execution_date],
            adv.loc[execution_date],
            sector_map,
            ticker,
            issuer_map,
        )
        if not pool:
            records.append(
                {
                    "execution_date": execution_date,
                    "ticker": ticker,
                    "pool_size": 0,
                    "status": "NO_MATCH",
                    "selection_index": -1,
                }
            )
            continue
        index = len(selections)
        selected = rng.choice(np.asarray(pool, dtype=object), size=draws, replace=True)
        selections.append(selected)
        records.append(
            {
                "execution_date": execution_date,
                "ticker": ticker,
                "pool_size": len(pool),
                "status": "MATCHED",
                "selection_index": index,
            }
        )
    return pd.DataFrame(records), selections


def evaluate_selected_controls(
    records,
    selections,
    opens,
    horizon,
    cost_rt=0.003,
    block_len=None,
    n_boot=2000,
    seed=42,
):
    calendar = pd.DatetimeIndex(opens.index)
    positions = {date: i for i, date in enumerate(calendar)}
    if not selections:
        return {"status": "INSUFFICIENT_COVERAGE", "evaluated_events": 0, "no_match": int((records["status"] == "NO_MATCH").sum()) if not records.empty else 0}

    n_draws = len(selections[0])
    observed = []
    random_matrix = []
    exec_dates = []
    issuers = []
    censored = 0
    missing_observed = 0
    no_match = int((records["status"] == "NO_MATCH").sum())

    for row in records.itertuples(index=False):
        if row.status != "MATCHED":
            continue
        i = positions[row.execution_date]
        j = i + horizon
        if j >= len(calendar):
            censored += 1
            continue
        chosen = selections[row.selection_index]
        entry = opens.iloc[i].reindex(chosen).to_numpy(dtype=float)
        exit_ = opens.iloc[j].reindex(chosen).to_numpy(dtype=float)
        valid = np.isfinite(entry) & np.isfinite(exit_) & (entry > 0) & (exit_ > 0)
        control_returns = np.full(n_draws, np.nan)
        control_returns[valid] = exit_[valid] / entry[valid] - 1.0 - cost_rt

        p0 = float(opens.iloc[i][row.ticker])
        p1 = float(opens.iloc[j][row.ticker])
        if np.isfinite(p0) and np.isfinite(p1) and p0 > 0 and p1 > 0:
            obs = p1 / p0 - 1.0 - cost_rt
        else:
            obs = np.nan
            missing_observed += 1

        observed.append(obs)
        random_matrix.append(control_returns)
        exec_dates.append(row.execution_date)
        issuers.append(row.ticker)

    if not observed:
        return {
            "status": "INSUFFICIENT_COVERAGE",
            "evaluated_events": 0,
            "right_censored": int(censored),
            "no_match": no_match,
        }

    obs_arr = np.asarray(observed, dtype=float)
    ctrl_arr = np.asarray(random_matrix, dtype=float)
    paired_valid = np.isfinite(obs_arr[:, None]) & np.isfinite(ctrl_arr)
    differences = np.where(paired_valid, obs_arr[:, None] - ctrl_arr, np.nan)
    counts = paired_valid.sum(axis=0)
    mean_differences = np.divide(
        np.nansum(differences, axis=0),
        counts,
        out=np.full(n_draws, np.nan),
        where=counts > 0,
    )
    usable = mean_differences[np.isfinite(mean_differences)]
    if len(usable) == 0:
        return {"status": "NO_VALID_OUTCOMES", "evaluated_events": int(len(obs_arr)), "right_censored": int(censored), "no_match": no_match}

    # Per-event mean paired excess return for issuer-clustered & calendar-block uncertainty
    ev_excess = np.nanmean(differences, axis=1)
    ev_ok = np.isfinite(ev_excess)
    ev_ex_ok = ev_excess[ev_ok]
    iss_ok = np.asarray(issuers)[ev_ok]
    dt_ok = pd.DatetimeIndex(np.asarray(exec_dates)[ev_ok])

    clu_se = issuer_clustered_se(ev_ex_ok, iss_ok)
    b_len = int(block_len or horizon)
    blk_ci = calendar_block_ci(pd.Series(ev_ex_ok, index=dt_ok), block_days=b_len, n_boot=n_boot, seed=seed)

    # Worst/best sensitivity bounds for missing control outcomes (using observed p05/p95)
    finite_ctrl = ctrl_arr[np.isfinite(ctrl_arr)]
    p05 = float(np.percentile(finite_ctrl, 5)) if len(finite_ctrl) else 0.0
    p95 = float(np.percentile(finite_ctrl, 95)) if len(finite_ctrl) else 0.0
    obs_ok_mask = np.isfinite(obs_arr)
    worst_ctrl = np.where(np.isfinite(ctrl_arr), ctrl_arr, p95)
    best_ctrl = np.where(np.isfinite(ctrl_arr), ctrl_arr, p05)
    bound_low = float(np.mean(obs_arr[obs_ok_mask, None] - worst_ctrl[obs_ok_mask])) * 10000.0 if obs_ok_mask.any() else np.nan
    bound_high = float(np.mean(obs_arr[obs_ok_mask, None] - best_ctrl[obs_ok_mask])) * 10000.0 if obs_ok_mask.any() else np.nan

    obs_mean = float(np.nanmean(obs_arr))
    ctrl_mean = float(np.nanmean(ctrl_arr))
    missing_ctrl_cnt = int(np.sum(~np.isfinite(ctrl_arr)))
    return {
        "status": "COMPLETE_CASE_DIAGNOSTIC",
        "evaluated_events": int(len(obs_arr)),
        "no_match": no_match,
        "right_censored": int(censored),
        "missing_observed": int(missing_observed),
        "missing_control_cells": missing_ctrl_cnt,
        "missing_control_fraction": float(np.mean(~np.isfinite(ctrl_arr))),
        "avg_pool_size": float(records.loc[records["status"] == "MATCHED", "pool_size"].mean()),
        "observed_mean_bps": obs_mean * 10000.0,
        "control_mean_bps": ctrl_mean * 10000.0,
        "mean_excess_bps": float(np.mean(usable) * 10000.0),
        "control_tail_fraction": float((1 + np.sum(usable <= 0)) / (1 + len(usable))),
        "issuer_clustered_se_bps": float(clu_se * 10000.0) if np.isfinite(clu_se) else np.nan,
        "issuer_clustered_ci_low_bps": float((np.mean(ev_ex_ok) - 1.96 * clu_se) * 10000.0) if np.isfinite(clu_se) else np.nan,
        "issuer_clustered_ci_high_bps": float((np.mean(ev_ex_ok) + 1.96 * clu_se) * 10000.0) if np.isfinite(clu_se) else np.nan,
        "calendar_block_days": b_len,
        "calendar_block_ci_low_bps": blk_ci["ci_low"] * 10000.0,
        "calendar_block_ci_high_bps": blk_ci["ci_high"] * 10000.0,
        "sensitivity_bound_low_bps": bound_low,
        "sensitivity_bound_high_bps": bound_high,
        "mean_paired_count": float(counts.mean()),
        "matched_coverage": float(paired_valid.mean()),
    }


def issuer_clustered_se(values: np.ndarray, issuers: np.ndarray) -> float:
    n = len(values)
    if n < 2:
        return np.nan
    mu = float(np.mean(values))
    uniq = np.unique(issuers)
    g = len(uniq)
    if g < 2:
        return float(np.std(values, ddof=1) / np.sqrt(n))
    ss = sum(float(np.sum(values[issuers == u] - mu)) ** 2 for u in uniq)
    return float(np.sqrt(max((g / (g - 1.0)) * ss / (n ** 2), 0.0)))


def calendar_block_ci(series: pd.Series, block_days: int = 40, n_boot: int = 2000, seed: int = 42) -> dict[str, float]:
    """Non-overlapping calendar-block bootstrap CI handling overlapping forward horizons."""
    if series.empty:
        return {"mean": np.nan, "ci_low": np.nan, "ci_high": np.nan}
    s = series.sort_index()
    start = s.index.min()
    block_ids = ((s.index - start).days // max(int(block_days), 1)).to_numpy()
    uniq_b = np.unique(block_ids)
    if len(uniq_b) < 2:
        mu = float(s.mean())
        return {"mean": mu, "ci_low": mu, "ci_high": mu}
    block_sums = np.array([float(s.iloc[block_ids == b].sum()) for b in uniq_b])
    block_cnts = np.array([int((block_ids == b).sum()) for b in uniq_b], dtype=float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(uniq_b), size=(n_boot, len(uniq_b)))
    means = block_sums[idx].sum(axis=1) / np.maximum(block_cnts[idx].sum(axis=1), 1.0)
    return {
        "mean": float(s.mean()),
        "ci_low": float(np.quantile(means, 0.025)),
        "ci_high": float(np.quantile(means, 0.975)),
    }


def leave_one_issuer_out(frame: pd.DataFrame, issuer_column: str, score_column: str, return_column: str) -> pd.DataFrame:
    clean = frame[[issuer_column, score_column, return_column]].dropna()
    rows = []
    for issuer in clean[issuer_column].unique():
        subset = clean.loc[clean[issuer_column] != issuer]
        if len(subset) < 20:
            continue
        ic = subset[score_column].corr(subset[return_column], method="spearman")
        rows.append({"excluded_issuer": issuer, "observations": int(len(subset)), "rank_ic": float(ic)})
    return pd.DataFrame(rows)


def issuer_concentration(frame: pd.DataFrame, issuer_column: str) -> dict:
    shares = frame[issuer_column].value_counts(normalize=True)
    if shares.empty:
        return {}
    hhi = float((shares ** 2).sum())
    return {
        "unique_issuers": int(len(shares)),
        "largest_issuer_share": float(shares.max()),
        "top_five_share": float(shares.head(5).sum()),
        "hhi": hhi,
        "effective_issuer_count": float(1.0 / hhi),
    }


def cohort_ic_summary(frame: pd.DataFrame, date_col: str, score_col: str, ret_col: str, min_n: int = 5) -> dict:
    """Compute comparable calendar-quarter cohort Spearman IC alongside pooled IC."""
    clean = frame[[date_col, score_col, ret_col]].dropna().copy()
    if clean.empty:
        return {"pooled_ic": np.nan, "cohort_mean_ic": np.nan, "n_cohorts": 0}
    pooled = float(clean[score_col].corr(clean[ret_col], method="spearman"))
    clean["qtr"] = pd.to_datetime(clean[date_col]).dt.to_period("Q")
    ics = []
    for _, grp in clean.groupby("qtr"):
        if len(grp) >= min_n and grp[score_col].nunique() > 1:
            v = grp[score_col].corr(grp[ret_col], method="spearman")
            if np.isfinite(v):
                ics.append(float(v))
    return {
        "pooled_ic": pooled,
        "cohort_mean_ic": float(np.mean(ics)) if ics else np.nan,
        "cohort_pos_share": float(np.mean(np.array(ics) > 0)) if ics else np.nan,
        "n_cohorts": len(ics),
    }
