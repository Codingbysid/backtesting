"""V3 trade ledger, dual weekly frequency distributions, and statistical robustness tests."""

from __future__ import annotations

import numpy as np

import pandas as pd

from src.ccfa_v3.frequency import verdict

from src.backtest.diagnostics import OverfittingDiagnostics
from src.config import BacktestConfig

LEDGER_COLS = [
    "event_id",
    "decision_date",
    "exec_date",
    "exit_date",
    "sleeve",
    "instruments",
    "direction",
    "gross_exposure",
    "holding_sessions",
    "gross_pnl",
    "fees",
    "borrow_cost",
    "total_cost",
    "net_pnl",
    "exit_reason",
]


def calc_sharpe(series: pd.Series) -> float:
    sd = float(series.std(ddof=1)) if len(series) > 1 else 0.0
    if sd <= 1e-12:
        return 0.0
    return float(series.mean() / sd * np.sqrt(252.0))


def weekly_distribution(counts_by_day: pd.Series) -> dict[str, float]:
    """Compute full calendar-week (W-FRI) distribution metrics including zero weeks and droughts."""
    if counts_by_day.empty:
        return {
            "weeks": 0,
            "mean": 0.0,
            "median": 0.0,
            "zero_week_share": 1.0,
            "one_week_share": 0.0,
            "two_week_share": 0.0,
            "three_week_share": 0.0,
            "four_plus_week_share": 0.0,
            "two_three_week_share": 0.0,
            "longest_drought_weeks": 0,
            "rolling_13w_min": 0.0,
            "rolling_13w_max": 0.0,
            "trimmed_mean": 0.0,
        }
    weekly = counts_by_day.resample("W-FRI").sum().fillna(0).astype(int)
    vals = weekly.to_numpy(dtype=int)

    longest_drought = 0
    cur_drought = 0
    for v in vals:
        if v == 0:
            cur_drought += 1
            if cur_drought > longest_drought:
                longest_drought = cur_drought
        else:
            cur_drought = 0

    roll13 = weekly.rolling(13, min_periods=13).mean().dropna()
    trimmed = weekly.iloc[1:-1] if len(weekly) > 2 else weekly

    return {
        "weeks": int(len(weekly)),
        "mean": float(weekly.mean()),
        "median": float(weekly.median()),
        "zero_week_share": float((weekly == 0).mean()),
        "one_week_share": float((weekly == 1).mean()),
        "two_week_share": float((weekly == 2).mean()),
        "three_week_share": float((weekly == 3).mean()),
        "four_plus_week_share": float((weekly >= 4).mean()),
        "two_three_week_share": float(weekly.between(2, 3).mean()),
        "longest_drought_weeks": int(longest_drought),
        "rolling_13w_min": float(roll13.min()) if not roll13.empty else float(weekly.mean()),
        "rolling_13w_max": float(roll13.max()) if not roll13.empty else float(weekly.mean()),
        "trimmed_mean": float(trimmed.mean()),
    }


def count_funded_economic_openings(
    portfolio_weights: pd.DataFrame,
    sleeve_weights_map: dict[str, pd.DataFrame] | None = None,
    sleeve_scale_map: dict[str, float | pd.Series] | None = None,
    eval_slice: slice | None = None,
) -> pd.Series:
    """
    Count distinct funded economic trade openings indexed by execution date (`[1:]`).

    Rules enforced:
    - A spread/pair/basket opened by a sleeve on a day = 1 trade (never k ticker legs).
    - Exits, rolls, resizes, and continuing holds = 0 new openings.
    - Signals canceled by portfolio netting (aggregate weight delta == 0 on those tickers) = 0.
    - If `sleeve_weights_map` is None, falls back to portfolio transitions from flat.
    """
    w_port = portfolio_weights.iloc[eval_slice] if eval_slice is not None else portfolio_weights
    held_port = w_port.shift(1, fill_value=0.0).copy()
    held_port.iloc[-1] = 0.0
    delta_port = held_port - held_port.shift(1, fill_value=0.0)

    if not sleeve_weights_map:
        active = held_port.abs().sum(axis=1) > 1e-12
        openings = (active & ~active.shift(1, fill_value=False)).astype(int)
        return openings.iloc[1:]

    opening_counts = pd.Series(0, index=held_port.index, dtype=int)
    seen = set()
    for s_name, sw in sleeve_weights_map.items():
        sw_sub = (sw.iloc[eval_slice] if eval_slice is not None else sw).reindex(w_port.index).fillna(0.0)
        raw_scale = (sleeve_scale_map or {}).get(s_name, 1.0)
        if isinstance(raw_scale, pd.Series):
            scale_series = raw_scale.reindex(w_port.index).fillna(0.0)
        else:
            scale_series = pd.Series(float(raw_scale), index=w_port.index)

        scaled_s = sw_sub.mul(scale_series, axis=0)
        held_s = scaled_s.shift(1, fill_value=0.0).copy()
        held_s.iloc[-1] = 0.0
        prev_s = held_s.shift(1, fill_value=0.0)

        active_s = held_s.abs().sum(axis=1) > 1e-12
        prev_active_s = prev_s.abs().sum(axis=1) > 1e-12
        flipped_s = active_s & prev_active_s & ((held_s * prev_s) < -1e-12).any(axis=1)
        new_sleeve_evt = (active_s & ~prev_active_s) | flipped_s

        for dt in held_s.index[new_sleeve_evt]:
            row_s = held_s.loc[dt]
            nonzero_cols = row_s.index[row_s.abs() > 1e-12]
            if len(nonzero_cols) == 0:
                continue
            d_port_row = delta_port.loc[dt, nonzero_cols]
            new = row_s[nonzero_cols]
            # Reducing an opposite exposure alone does not fund a new position.
            funded = (d_port_row * new > 1e-10) & (held_port.loc[dt, nonzero_cols] * new > 1e-10)
            key = (dt, tuple(sorted((col, np.sign(new[col])) for col in nonzero_cols)))
            if funded.any() and key not in seen:
                seen.add(key)
                opening_counts.loc[dt] += 1

    return opening_counts.iloc[1:]


def build_v3_trade_ledger(
    strategy_name: str,
    weights: pd.DataFrame,
    path: pd.DataFrame,
    eval_slice: slice | None = None,
) -> pd.DataFrame:
    """Build completed-episode portfolio trade ledger with decision/execution dates, fees, and borrow."""
    w_sub = weights.iloc[eval_slice] if eval_slice is not None else weights
    held = w_sub.shift(1, fill_value=0.0).copy()
    held.iloc[-1] = 0.0
    held = held.loc[path.index]

    dates = path.index
    exp_arr = path["exposure"].to_numpy(dtype=float)
    gross_arr = path["gross"].to_numpy(dtype=float)
    fees_arr = path["fees"].to_numpy(dtype=float)
    carry_arr = path["carry"].to_numpy(dtype=float)
    cost_arr = path["total_cost"].to_numpy(dtype=float)
    net_arr = path["net"].to_numpy(dtype=float)

    rows: list[dict] = []
    start_idx: int | None = None
    ep_num = 0

    for i, exp in enumerate(exp_arr):
        if exp > 1e-12 and start_idx is None:
            start_idx = i
        elif exp <= 1e-12 and start_idx is not None:
            ep_num += 1
            last_active = i - 1
            exec_dt = dates[start_idx]
            pos_in_w = w_sub.index.get_loc(exec_dt)
            dec_dt = w_sub.index[pos_in_w - 1] if pos_in_w > 0 else exec_dt
            init_row = held.iloc[start_idx]
            active_cols = [c for c in held.columns if abs(float(init_row[c])) > 1e-10]
            direction = ",".join(f"{c}:{'L' if init_row[c] > 0 else 'S'}" for c in active_cols[:6])
            if len(active_cols) > 6:
                direction += f"...(+{len(active_cols) - 6})"

            rows.append(
                {
                    "event_id": f"{strategy_name}#{ep_num:04d}",
                    "decision_date": str(dec_dt.date()),
                    "exec_date": str(exec_dt.date()),
                    "exit_date": str(dates[i].date()),
                    "sleeve": strategy_name,
                    "instruments": ",".join(active_cols) if len(active_cols) <= 6 else f"{len(active_cols)}_names",
                    "direction": direction,
                    "gross_exposure": float(exp_arr[start_idx]),
                    "holding_sessions": int(last_active - start_idx + 1),
                    "gross_pnl": float(np.prod(1.0 + gross_arr[start_idx : i + 1]) - 1.0),
                    "fees": float(np.sum(fees_arr[start_idx : i + 1])),
                    "borrow_cost": float(np.sum(carry_arr[start_idx : i + 1])),
                    "total_cost": float(np.sum(cost_arr[start_idx : i + 1])),
                    "net_pnl": float(np.prod(1.0 + net_arr[start_idx : i + 1]) - 1.0),
                    "exit_reason": "normal_exit",
                    "_start_idx": start_idx,
                    "_end_idx": i,
                }
            )
            start_idx = None

    if start_idx is not None:
        ep_num += 1
        last_active = len(exp_arr) - 1
        exec_dt = dates[start_idx]
        pos_in_w = w_sub.index.get_loc(exec_dt)
        dec_dt = w_sub.index[pos_in_w - 1] if pos_in_w > 0 else exec_dt
        init_row = held.iloc[start_idx]
        active_cols = [c for c in held.columns if abs(float(init_row[c])) > 1e-10]
        direction = ",".join(f"{c}:{'L' if init_row[c] > 0 else 'S'}" for c in active_cols[:6])
        if len(active_cols) > 6:
            direction += f"...(+{len(active_cols) - 6})"

        rows.append(
            {
                "event_id": f"{strategy_name}#{ep_num:04d}",
                "decision_date": str(dec_dt.date()),
                "exec_date": str(exec_dt.date()),
                "exit_date": str(dates[last_active].date()),
                "sleeve": strategy_name,
                "instruments": ",".join(active_cols) if len(active_cols) <= 6 else f"{len(active_cols)}_names",
                "direction": direction,
                "gross_exposure": float(exp_arr[start_idx]),
                "holding_sessions": int(last_active - start_idx + 1),
                "gross_pnl": float(np.prod(1.0 + gross_arr[start_idx : last_active + 1]) - 1.0),
                "fees": float(np.sum(fees_arr[start_idx : last_active + 1])),
                "borrow_cost": float(np.sum(carry_arr[start_idx : last_active + 1])),
                "total_cost": float(np.sum(cost_arr[start_idx : last_active + 1])),
                "net_pnl": float(np.prod(1.0 + net_arr[start_idx : last_active + 1]) - 1.0),
                "exit_reason": "terminal_liquidation",
                "_start_idx": start_idx,
                "_end_idx": last_active,
            }
        )

    if not rows:
        return pd.DataFrame(columns=LEDGER_COLS + ["_start_idx", "_end_idx"])
    return pd.DataFrame(rows)


def sharpe_ex_best_k(path: pd.DataFrame, ledger: pd.DataFrame, k: int = 3) -> float:
    if ledger.empty or len(ledger) <= k:
        return 0.0
    top_k = ledger.sort_values("net_pnl", ascending=False).head(k)
    net_arr = path["net"].to_numpy(dtype=float, copy=True)
    for _, row in top_k.iterrows():
        s = int(row["_start_idx"])
        e = int(row["_end_idx"])
        net_arr[s : e + 1] = 0.0
    return calc_sharpe(pd.Series(net_arr, index=path.index))


def paired_block_bootstrap_diff(
    cand_net: pd.Series,
    v1_net: pd.Series,
    block_len: int = 5,
    n_boot: int = 2000,
    seed: int = 42,
) -> tuple[float, float, float, float]:
    """Paired circular block bootstrap for Sharpe(cand) - Sharpe(V1). Returns (obs_diff, ci_lo, ci_hi, p_val)."""
    aligned = pd.concat([cand_net.rename("c"), v1_net.rename("v")], axis=1).dropna()
    if len(aligned) < 20:
        return 0.0, float("nan"), float("nan"), float("nan")
    c = aligned["c"].to_numpy(dtype=float)
    v = aligned["v"].to_numpy(dtype=float)
    obs = calc_sharpe(aligned["c"]) - calc_sharpe(aligned["v"])
    n = len(c)
    b = min(block_len, n)
    n_blocks = int(np.ceil(n / b))
    rng = np.random.default_rng(seed)
    diffs = np.empty(n_boot, dtype=float)
    sqrt252 = np.sqrt(252.0)
    for k in range(n_boot):
        starts = rng.integers(0, n, size=n_blocks)
        idx = np.concatenate([(np.arange(s, s + b) % n) for s in starts])[:n]
        cs, vs = c[idx], v[idx]
        csd = float(np.std(cs, ddof=1))
        vsd = float(np.std(vs, ddof=1))
        csr = float(np.mean(cs) / csd * sqrt252) if csd > 1e-12 else 0.0
        vsr = float(np.mean(vs) / vsd * sqrt252) if vsd > 1e-12 else 0.0
        diffs[k] = csr - vsr
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    # One-sided p-value: probability cand beats V1 <= 0
    pval = float(np.mean(diffs <= 0.0))
    return float(obs), float(lo), float(hi), pval


def summarize_v3_strategy(
    name: str,
    path_1x: pd.DataFrame,
    path_15x: pd.DataFrame,
    path_20x: pd.DataFrame,
    path_30x: pd.DataFrame,
    path_delay1: pd.DataFrame,
    ledger: pd.DataFrame,
    funded_openings: pd.Series,
    v1_net: pd.Series,
    outer_blocks: int = 8,
    n_trials: int = 1,
) -> dict:
    """Compute all 19+ required metrics for the V3 strategy comparison table."""
    net = path_1x["net"]
    gross = path_1x["gross"]
    n = len(net)
    eq = (1.0 + net).cumprod()
    peak = eq.cummax().clip(lower=1.0)
    dd = eq / peak - 1.0
    years = n / 252.0
    cagr = float(eq.iloc[-1] ** (1.0 / years) - 1.0) if years > 0 and eq.iloc[-1] > 0 else 0.0
    max_dd = float(dd.min()) if n else 0.0
    calmar = float(cagr / abs(max_dd)) if max_dd < 0 else 0.0

    kpi1_dist = weekly_distribution(path_1x["entry"])
    kpi2_dist = weekly_distribution(funded_openings)

    # Execution row zero corresponds to the first decision of block zero.
    # Preserve the shorter final block instead of moving earlier boundaries.
    fold_srs = [calc_sharpe(net.iloc[i * 63 : None if i == outer_blocks - 1 else (i + 1) * 63])
                for i in range(outer_blocks) if i * 63 < n]
    if n > outer_blocks * 63 + 1:  # last row can be liquidation only
        raise ValueError("selection log does not cover evaluation path")
    pos_folds = float(np.mean(np.array(fold_srs) > 0)) if fold_srs else float("nan")

    dsr_diag = OverfittingDiagnostics(BacktestConfig(frequency="B", periods_per_year=252))
    if net.std(ddof=1) > 1e-12:
        dsr_prob = float(dsr_diag.deflated_sharpe_ratio(net, n_trials=max(1, n_trials)).deflated_sharpe_ratio)
    else:
        dsr_prob = 0.0

    sr_ex3 = sharpe_ex_best_k(path_1x, ledger, k=3)
    obs_diff, ci_lo, ci_hi, boot_p = paired_block_bootstrap_diff(net, v1_net)

    sr_1x = calc_sharpe(net)
    sr_15 = calc_sharpe(path_15x["net"])
    sr_20 = calc_sharpe(path_20x["net"])
    sr_30 = calc_sharpe(path_30x["net"])
    sr_delay1 = calc_sharpe(path_delay1["net"])

    expectancy = float(ledger["net_pnl"].mean()) if not ledger.empty else 0.0

    passes_perf = (
        sr_1x >= 1.40
        and abs(max_dd) <= 0.12
        and expectancy > 0.0
        and sr_15 > 0.0
        and sr_ex3 > 0.0
        and (np.isfinite(pos_folds) and pos_folds >= 0.75)
    )
    if passes_perf:
        rec = verdict(True, kpi1_dist["mean"])
    elif sr_1x > 0.5 and sr_15 > 0.0 and expectancy > 0.0 and abs(max_dd) <= 0.12:
        rec = "RESEARCH_DIVERSIFIER"
    else:
        rec = "REJECT"

    return {
        "Strategy": name,
        "Net_Sharpe": sr_1x,
        "Gross_Sharpe": calc_sharpe(gross),
        "CAGR": cagr,
        "Maximum_Drawdown": max_dd,
        "Calmar": calmar,
        "Completed_Trades": int(len(ledger)),
        "Genuine_Entries_Per_Week": kpi1_dist["mean"],
        "Independent_Events_Per_Week": kpi2_dist["mean"],
        "Pct_Zero_Trade_Weeks": kpi1_dist["zero_week_share"],
        "Pct_Weeks_2_3_Trades": kpi1_dist["two_three_week_share"],
        "Annual_Turnover": float(path_1x["turnover"].mean() * 252.0),
        "Annual_Transaction_Costs": float(path_1x["total_cost"].mean() * 252.0),
        "Net_Expectancy": expectancy,
        "Sharpe_1_5x_Costs": sr_15,
        "Sharpe_2x_Costs": sr_20,
        "Sharpe_3x_Costs": sr_30,
        "Sharpe_Delay_1d": sr_delay1,
        "Positive_Validation_Folds": pos_folds,
        "Deflated_Sharpe_Probability": dsr_prob,
        "Sharpe_Ex_Best_3": sr_ex3,
        "Pct_Time_Invested": float((path_1x["exposure"] > 1e-12).mean()),
        "Annual_Fees": float(path_1x["fees"].mean() * 252.0),
        "Annual_Borrow": float(path_1x["carry"].mean() * 252.0),
        "Sharpe_Diff_vs_V1": obs_diff,
        "Bootstrap_CI95_Low": ci_lo,
        "Bootstrap_CI95_High": ci_hi,
        "Bootstrap_p_vs_V1": boot_p,
        "Recommendation": rec,
    }
