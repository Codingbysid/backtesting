"""Phase V2.2: Nested inner-validation pair selection, portfolio mixes, and 5,000-draw random controls."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.ccfa_v2_1.relative_value import DEFAULT_PAIRS, causal_rolling_ols_spread, generate_rv_weights
from src.ccfa_v3.engine import simulate_v3
from src.ccfa_v3.metrics import calc_sharpe


def cap_portfolio(w: pd.DataFrame) -> pd.DataFrame:
    """Net ticker exposures first, then enforce gross <= 1.0 and single-name |w_i| <= 0.50."""
    # Scale down any single ticker > 0.50, then scale down total gross > 1.0.
    name_scale = (2.0 * w.abs().max(axis=1)).clip(lower=1.0)
    capped = w.div(name_scale, axis=0)
    gross_scale = capped.abs().sum(axis=1).clip(lower=1.0)
    return capped.div(gross_scale, axis=0)


def build_pair_books(
    closes: pd.DataFrame,
    eligible: pd.DataFrame,
    all_columns: pd.Index,
) -> dict[str, pd.DataFrame]:
    """Build causal rolling-OLS RV weight frames for all 10 DEFAULT_PAIRS, masked to eligible dates."""
    books: dict[str, pd.DataFrame] = {}
    for a, b, _ in DEFAULT_PAIRS:
        if a not in closes.columns or b not in closes.columns:
            continue
        z_df = causal_rolling_ols_spread(closes[a], closes[b])
        w_pair = generate_rv_weights(z_df, a, b)
        # Zero out any decision day where either leg is ineligible
        pair_elig = eligible[a].astype(bool) & eligible[b].astype(bool)
        w_pair = w_pair.where(pair_elig, 0.0)
        books[f"{a}_{b}"] = cap_portfolio(w_pair.reindex(columns=all_columns, fill_value=0.0))
    return books


def nested_select_pair(
    pairs: dict[str, pd.DataFrame],
    opens: pd.DataFrame,
    cost_bps: pd.DataFrame,
    borrow_bps: pd.DataFrame,
    eligible: pd.DataFrame,
    train_end: int,
    n_inner_folds: int = 2,
    inner_purge: int = 10,
) -> tuple[str | None, dict[str, float]]:
    """
    Rank eligible pairs strictly on inner chronological validation folds inside `[0 : train_end]`.
    Each inner validation fold is purged by `inner_purge` sessions and scored at 1.5x costs.
    """
    if train_end < 150:
        return None, {}

    # Warmup of rolling spread is ~60 bars, so start inner validation blocks after bar 90
    val_start_min = min(90, train_end // 2)
    val_blocks = np.array_split(np.arange(val_start_min, train_end), n_inner_folds)
    inner_scores: dict[str, float] = {}

    for name in sorted(pairs):
        w_tr = pairs[name].iloc[:train_end]
        op_tr = opens.iloc[:train_end]
        c_tr = cost_bps.iloc[:train_end]
        b_tr = borrow_bps.iloc[:train_end]
        el_tr = eligible.iloc[:train_end]
        if (w_tr.ne(0.0) & ~el_tr.astype(bool)).any().any():
            continue

        fold_srs: list[float] = []
        fold_means: list[float] = []
        total_entries = 0

        for blk in val_blocks:
            v_start = int(blk[0]) + inner_purge
            v_end = int(blk[-1]) + 1
            if v_end - v_start < 25:
                continue
            w_fold = w_tr.iloc[v_start:v_end].copy()
            # Avoid entering mid-episode at inner validation start
            if v_start > 0 and w_tr.iloc[v_start - 1].abs().sum() > 0:
                first_flat = (w_fold.abs().sum(axis=1) == 0).cumsum()
                w_fold.loc[first_flat == 0] = 0.0
            if w_fold.abs().sum().sum() == 0:
                continue
            p_fold = simulate_v3(
                w_fold,
                op_tr.iloc[v_start:v_end],
                c_tr.iloc[v_start:v_end],
                b_tr.iloc[v_start:v_end],
                stress=1.5,
            )
            total_entries += int(p_fold["entry"].sum())
            fold_srs.append(calc_sharpe(p_fold["net"]))
            fold_means.append(float(p_fold["net"].mean()))

        if total_entries >= 3 and fold_srs and float(np.mean(fold_means)) > 0.0 and float(np.mean(fold_srs)) > 0.0:
            inner_scores[name] = float(np.mean(fold_srs))

    winner = max(sorted(inner_scores), key=inner_scores.get, default=None)
    return winner, inner_scores


def build_nested_rv_and_mixes(
    base: pd.DataFrame,
    moderate: pd.DataFrame,
    basket: pd.DataFrame,
    pairs: dict[str, pd.DataFrame],
    opens: pd.DataFrame,
    cost_bps: pd.DataFrame,
    borrow_bps: pd.DataFrame,
    eligible: pd.DataFrame,
    warmup_end: int = 252,
    block_len: int = 63,
    purge: int = 10,
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """
    Build V2.2 nested dynamic RV weights, portfolio mixes (P2..P8), and outer selection log.
    """
    n = len(opens)
    rv = base * 0.0
    invvol_mix = base * 0.0
    log_rows: list[dict] = []

    for start in range(warmup_end, n - 2, block_len):
        train_end = start - purge
        winner, scores_map = nested_select_pair(
            pairs, opens, cost_bps, borrow_bps, eligible, train_end=train_end
        )
        stop = min(start + block_len, n)

        if winner is not None:
            chosen = pairs[winner].iloc[start:stop].copy()
            # Avoid starting mid-episode at outer selection boundary
            if start > 0 and pairs[winner].iloc[start - 1].abs().sum() > 0:
                flat_seen = (chosen.abs().sum(axis=1) == 0).cumsum()
                chosen.loc[flat_seen == 0] = 0.0
            rv.iloc[start:stop] = chosen

        # Training-only inverse-vol allocation between Production A (`base`) and `rv` (using realized prefix up to train_end)
        p_base_tr = simulate_v3(base.iloc[:train_end], opens.iloc[:train_end], cost_bps.iloc[:train_end], borrow_bps.iloc[:train_end])
        p_rv_tr = simulate_v3(rv.iloc[:train_end], opens.iloc[:train_end], cost_bps.iloc[:train_end], borrow_bps.iloc[:train_end])
        v_base = float(p_base_tr["net"].std(ddof=1))
        v_rv = float(p_rv_tr["net"].std(ddof=1))
        if v_base > 1e-8 and v_rv > 1e-8 and p_rv_tr["entry"].sum() >= 3:
            inv_b = 1.0 / v_base
            inv_r = 1.0 / v_rv
            wb = inv_b / (inv_b + inv_r)
            wr = inv_r / (inv_b + inv_r)
        elif winner is not None:
            wb, wr = 0.70, 0.30
        else:
            wb, wr = 1.0, 0.0

        invvol_mix.iloc[start:stop] = cap_portfolio(wb * base.iloc[start:stop] + wr * rv.iloc[start:stop])

        log_rows.append(
            {
                "train_through": str(opens.index[train_end - 1].date()),
                "decision_start": str(opens.index[start].date()),
                "decision_end": str(opens.index[stop - 1].date()),
                "selected_pair": winner or "cash",
                "inner_best_sharpe_1_5x": float(scores_map[winner]) if winner else np.nan,
                "n_positive_pairs": int(len(scores_map)),
                "invvol_w_prod": float(wb),
                "invvol_w_rv": float(wr),
            }
        )

    books = {
        "V1_production_noborrow": base,
        "V1_production": base,
        "V21_exploratory_FRO_INSW": pairs["FRO_INSW"],
        "V22_nested_rv": rv,
        "P2_80_20_prod_rv": cap_portfolio(0.80 * base + 0.20 * rv),
        "P3_70_30_prod_rv": cap_portfolio(0.70 * base + 0.30 * rv),
        "P4_80_20_basket_rv": cap_portfolio(0.80 * basket + 0.20 * rv),
        "P5_70_30_basket_rv": cap_portfolio(0.70 * basket + 0.30 * rv),
        "P6_70_30_mod_rv": cap_portfolio(0.70 * moderate + 0.30 * rv),
        "P7_invvol_prod_rv": invvol_mix,
        "P8_gross_norm_prod_rv": cap_portfolio(base + rv),
    }
    return books, pd.DataFrame(log_rows)


def matched_random_timing_control(
    weights: pd.DataFrame,
    opens: pd.DataFrame,
    cost_bps: pd.DataFrame,
    borrow_bps: pd.DataFrame,
    eligible: pd.DataFrame,
    eval_slice: slice,
    n_draws: int = 5000,
    seed: int = 42,
) -> dict[str, float]:
    """
    Fast vectorized matched random timing control matching exact episode count,
    leg weights/directions, durations, and eligibility across `n_draws` permutations.
    """
    w_eval = weights.iloc[eval_slice]
    op_eval = opens.iloc[eval_slice]
    c_eval = cost_bps.iloc[eval_slice]
    b_eval = borrow_bps.iloc[eval_slice]
    el_eval = eligible.iloc[eval_slice]

    obs_path = simulate_v3(w_eval, op_eval, c_eval, b_eval)
    obs_sr = calc_sharpe(obs_path["net"])

    # Extract episode templates (weight matrix rows during active period)
    held_obs = w_eval.shift(1, fill_value=0.0).copy()
    held_obs.iloc[-1] = 0.0
    active = held_obs.abs().sum(axis=1) > 1e-12
    templates: list[np.ndarray] = []
    start_i: int | None = None
    w_np = held_obs.to_numpy(dtype=float)
    for i, act in enumerate(active.to_numpy()):
        if act and start_i is None:
            start_i = i
        elif not act and start_i is not None:
            templates.append(w_np[start_i:i])
            start_i = None
    if start_i is not None:
        templates.append(w_np[start_i : len(w_np) - 1])

    if not templates:
        return {"obs_sharpe": obs_sr, "valid_draws": 0, "rejected_draws": n_draws, "exceedances": 0, "p_value": 1.0}

    ret_arr = op_eval.shift(-1).div(op_eval).sub(1.0).fillna(0.0).to_numpy(dtype=float)
    cost_arr = c_eval.to_numpy(dtype=float)
    borrow_arr = b_eval.to_numpy(dtype=float)
    elig_arr = el_eval.to_numpy(dtype=bool)
    days_arr = op_eval.index.to_series().diff().shift(-1).dt.days.fillna(0.0).to_numpy(dtype=float)

    n_bars, n_cols = w_np.shape
    rng = np.random.default_rng(seed)
    valid_draws = 0
    rejected_draws = 0
    exceedances = 0
    sqrt252 = np.sqrt(252.0)

    # Precompute active column indices per template for fast eligibility checking
    tmpl_info = [(tmpl, len(tmpl), np.any(tmpl != 0.0, axis=0)) for tmpl in templates]

    for _ in range(n_draws):
        sim_w = np.zeros((n_bars, n_cols), dtype=float)
        occupied = np.zeros(n_bars, dtype=bool)
        ok_draw = True
        for tmpl, dur, col_mask in tmpl_info:
            max_start = n_bars - 1 - dur
            if max_start <= 1:
                ok_draw = False
                break
            placed = False
            for _attempt in range(25):
                s = int(rng.integers(1, max_start))
                if occupied[s : s + dur + 1].any():
                    continue
                if not elig_arr[s : s + dur, col_mask].all():
                    continue
                sim_w[s : s + dur] = tmpl
                occupied[s : s + dur + 1] = True
                placed = True
                break
            if not placed:
                ok_draw = False
                break

        if not ok_draw:
            rejected_draws += 1
            continue

        valid_draws += 1
        prev_w = np.vstack([np.zeros((1, n_cols)), sim_w[:-1]])
        delta = np.abs(sim_w - prev_w)
        fees = np.sum(delta * cost_arr, axis=1) / 10_000.0
        carry = np.sum(np.maximum(-sim_w, 0.0) * borrow_arr, axis=1) * days_arr / 365.0 / 10_000.0
        gross = np.sum(sim_w * ret_arr, axis=1)
        net = (gross - fees - carry)[1:]
        sd = float(np.std(net, ddof=1))
        sr = float(np.mean(net) / sd * sqrt252) if sd > 1e-12 else 0.0
        if sr >= obs_sr:
            exceedances += 1

    p_val = float((1 + exceedances) / (1 + valid_draws)) if valid_draws > 0 else 1.0
    return {
        "obs_sharpe": obs_sr,
        "valid_draws": int(valid_draws),
        "rejected_draws": int(rejected_draws),
        "exceedances": int(exceedances),
        "p_value": p_val,
    }
