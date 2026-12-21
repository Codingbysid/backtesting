"""Matched random-entry controls (industry, decision session, lagged liquidity, horizon, cost)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha.config import TICKER_TO_SECTOR


def run_matched_random_controls(
    top_events_study: pd.DataFrame,
    opens: pd.DataFrame,
    closes: pd.DataFrame,
    volumes: pd.DataFrame,
    eligible: pd.DataFrame,
    horizon: int,
    cost_rt: float = 0.0030,
    n_draws: int = 500,
    seed: int = 42,
) -> dict:
    """Compare realized mean net return of top-20% fundamental events to 500 matched random controls.

    Matches every event on:
      - Exact same decision session (`execution_date`)
      - Exact same industry/sector
      - Same lagged 20d dollar-volume liquidity half (high vs low ADV within eligible peers)
      - Exact same holding period (`horizon`) and round-trip cost (`cost_rt`)
    Never matches using future outcomes.
    """
    if top_events_study.empty or f"fwd_net_{horizon}" not in top_events_study.columns:
        return {"status": "INSUFFICIENT_COVERAGE", "draws": 0, "observed_mean_bps": np.nan, "p_value": np.nan}

    top = top_events_study.loc[top_events_study[f"fwd_net_{horizon}"].notna()].copy()
    if top.empty:
        return {"status": "INSUFFICIENT_COVERAGE", "draws": 0, "observed_mean_bps": np.nan, "p_value": np.nan}

    cal = pd.DatetimeIndex(opens.index)
    date_to_pos = {d: i for i, d in enumerate(cal)}
    eq_cols = list(eligible.columns)
    op_arr = opens[eq_cols].to_numpy(dtype=float)
    elig_arr = eligible.to_numpy(dtype=bool)
    adv20 = (closes[eq_cols] * volumes[eq_cols]).shift(1).rolling(20, min_periods=10).mean().to_numpy(dtype=float)
    col_to_j = {c: j for j, c in enumerate(eq_cols)}
    sec_of_j = [TICKER_TO_SECTOR.get(c, "Unknown") for c in eq_cols]
    n_bars = len(cal)

    # Precompute forward net returns matrix for this horizon
    fwd = np.full_like(op_arr, np.nan)
    if horizon < n_bars:
        o0 = op_arr[:-horizon]
        o1 = op_arr[horizon:]
        good = np.isfinite(o0) & (o0 > 0) & np.isfinite(o1) & (o1 > 0)
        fwd[:-horizon] = np.where(good, (o1 / o0 - 1.0) - cost_rt, np.nan)

    # Build match pool indices per event (exact date, sector, lagged ADV half)
    pools: list[np.ndarray] = []
    obs_vals: list[float] = []
    for row in top.itertuples(index=False):
        ex_dt = pd.Timestamp(row.execution_date).normalize()
        e_i = date_to_pos.get(ex_dt)
        if e_i is None or e_i >= n_bars - horizon:
            continue
        sec = str(row.sector)
        tk_j = col_to_j.get(str(row.ticker))
        if tk_j is None:
            continue
        cands = [
            j for j in range(len(eq_cols))
            if elig_arr[e_i, j] and sec_of_j[j] == sec and np.isfinite(fwd[e_i, j])
        ]
        if not cands:
            continue
        # Match lagged ADV half (above/below median among same-sector peers)
        adv_cands = np.array([adv20[e_i, j] for j in cands], dtype=float)
        tk_adv = adv20[e_i, tk_j]
        if np.isfinite(tk_adv) and np.isfinite(adv_cands).sum() >= 4:
            med_adv = float(np.nanmedian(adv_cands))
            if tk_adv >= med_adv:
                sub = [j for j, a in zip(cands, adv_cands) if np.isfinite(a) and a >= med_adv]
            else:
                sub = [j for j, a in zip(cands, adv_cands) if np.isfinite(a) and a < med_adv]
            if sub:
                cands = sub
        pools.append(fwd[e_i, np.array(cands, dtype=int)])
        obs_vals.append(float(getattr(row, f"fwd_net_{horizon}")))

    if not pools:
        return {"status": "INSUFFICIENT_COVERAGE", "draws": 0, "observed_mean_bps": np.nan, "p_value": np.nan}

    rng = np.random.default_rng(seed)
    n_ev = len(pools)
    obs_mean = float(np.mean(obs_vals))
    draw_means = np.empty(n_draws, dtype=float)
    for d in range(n_draws):
        total = 0.0
        for p_arr in pools:
            total += float(p_arr[rng.integers(0, len(p_arr))])
        draw_means[d] = total / n_ev

    p_val = float(np.mean(draw_means >= obs_mean))
    return {
        "status": "OK",
        "draws": int(n_draws),
        "n_matched_events": int(n_ev),
        "horizon": int(horizon),
        "observed_mean_bps": round(obs_mean * 1e4, 2),
        "control_median_bps": round(float(np.median(draw_means)) * 1e4, 2),
        "control_mean_bps": round(float(np.mean(draw_means)) * 1e4, 2),
        "control_p95_bps": round(float(np.percentile(draw_means, 95)) * 1e4, 2),
        "excess_vs_control_bps": round((obs_mean - float(np.mean(draw_means))) * 1e4, 2),
        "p_value": round(p_val, 4),
    }
