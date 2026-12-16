"""V3 next-open execution engine with borrow, delay, eligibility checks, and fixed-share drift reconciliation."""

from __future__ import annotations

import numpy as np
import pandas as pd


def simulate_v3(
    weights: pd.DataFrame,
    opens: pd.DataFrame,
    cost_bps: pd.DataFrame,
    borrow_bps: pd.DataFrame,
    eligible: pd.DataFrame | None = None,
    stress: float = 1.0,
    delay_sessions: int = 0,
    use_borrow: bool = True,
) -> pd.DataFrame:
    """
    Next-open execution engine.

    Weights are indexed by decision date (close t). Standard execution (`delay_sessions=0`)
    enters at open[t+1] and earns open[t+2]/open[t+1] - 1. Terminal positions are
    liquidated on the final available open (`iloc[-1]`).
    """
    if delay_sessions < 0:
        raise ValueError("delay_sessions must be non-negative")
    if not weights.index.equals(opens.index) or not weights.columns.equals(opens.columns):
        raise ValueError("weights and opens calendars/columns must match")
    if len(weights) < 3 + delay_sessions:
        raise ValueError("insufficient trading sessions")
    for frame in (cost_bps, borrow_bps):
        if not frame.index.equals(weights.index) or not frame.columns.equals(weights.columns):
            raise ValueError("cost/borrow index or columns misaligned")
        if not np.isfinite(frame.to_numpy()).all() or (frame.to_numpy() < 0).any():
            raise ValueError("invalid cost or borrow values")
    if not np.isfinite(weights.to_numpy()).all():
        raise ValueError("non-finite weights")
    if weights.abs().sum(axis=1).max() > 1.000001 or weights.abs().max().max() > 0.500001:
        raise ValueError("exposure limit exceeded (gross <= 1.0, single name <= 0.50)")

    held = weights.shift(1 + delay_sessions, fill_value=0.0).copy()
    held.iloc[-1] = 0.0

    if eligible is not None:
        if not eligible.index.equals(weights.index) or not eligible.columns.equals(weights.columns):
            raise ValueError("eligible mask misaligned")
        if (held.ne(0.0) & ~eligible.astype(bool)).any().any():
            raise ValueError("unavailable requested position on ineligible ticker")

    prev = held.shift(1, fill_value=0.0)
    delta = (held - prev).abs()
    ret = opens.shift(-1).div(opens).sub(1.0)

    if ((held.ne(0.0) & ~np.isfinite(ret.to_numpy())) | (delta.gt(0.0) & ~np.isfinite(opens.to_numpy()))).any().any():
        raise ValueError("missing active open or return, resolve corporate action or delisting")

    days = opens.index.to_series().diff().shift(-1).dt.days.fillna(0.0)
    fees = delta.mul(cost_bps).sum(axis=1) / 10_000.0
    if use_borrow:
        carry = (-held.clip(upper=0.0)).mul(borrow_bps).sum(axis=1) * days / 365.0 / 10_000.0
    else:
        carry = pd.Series(0.0, index=weights.index, dtype=float)

    total_cost = stress * (fees + carry)
    gross = held.mul(ret).sum(axis=1)
    net = gross - total_cost
    active = held.abs().sum(axis=1) > 1e-12
    entry = (active & ~active.shift(1, fill_value=False)).astype(int)

    out = pd.DataFrame(
        {
            "gross": gross,
            "fees": stress * fees,
            "carry": stress * carry,
            "total_cost": total_cost,
            "net": net,
            "entry": entry,
            "fills": delta.gt(1e-10).sum(axis=1),
            "turnover": delta.sum(axis=1),
            "exposure": held.abs().sum(axis=1),
        },
        index=weights.index,
    )
    return out.iloc[1 + delay_sessions :]


def reconcile_fixed_share_drift(
    weights: pd.DataFrame,
    opens: pd.DataFrame,
    cost_bps: pd.DataFrame,
    borrow_bps: pd.DataFrame,
    stress: float = 1.0,
) -> dict[str, float]:
    """
    Reconcile:
      1. Zero-drift target-weight proxy (`simulate_v3`, where `delta = |target_t - target_{t-1}|`).
      2. True constant-target-weight daily rebalancing (trading `|target_t - drifted_w_{t-1}|` daily).
      3. Fixed-share drift (rebalancing only when `target_t` changes from `target_{t-1}`).
    """
    approx_path = simulate_v3(weights, opens, cost_bps, borrow_bps, stress=stress)

    held_target = weights.shift(1, fill_value=0.0).copy()
    held_target.iloc[-1] = 0.0
    w_arr = held_target.to_numpy(dtype=float)
    op_arr = opens.to_numpy(dtype=float)
    c_arr = cost_bps.to_numpy(dtype=float)
    b_arr = borrow_bps.to_numpy(dtype=float)
    days_arr = opens.index.to_series().diff().shift(-1).dt.days.fillna(0.0).to_numpy(dtype=float)

    n_rows, n_cols = w_arr.shape

    def _run_drift_mode(rebalance_daily: bool) -> tuple[pd.Series, float, float]:
        cur_w = np.zeros(n_cols, dtype=float)
        prev_target = np.zeros(n_cols, dtype=float)
        nets = np.zeros(n_rows, dtype=float)
        turnovers = np.zeros(n_rows, dtype=float)
        costs = np.zeros(n_rows, dtype=float)

        for i in range(1, n_rows):
            target_i = w_arr[i]
            target_changed = (i == n_rows - 1) or not np.allclose(target_i, prev_target, atol=1e-12)
            if rebalance_daily or target_changed:
                trade_w = np.abs(target_i - cur_w)
                active_w = target_i
            else:
                trade_w = np.zeros(n_cols, dtype=float)
                active_w = cur_w

            fee_i = float(np.sum(trade_w * c_arr[i]) / 10_000.0)
            carry_i = float(np.sum(np.maximum(-active_w, 0.0) * b_arr[i]) * days_arr[i] / 365.0 / 10_000.0)
            cost_i = stress * (fee_i + carry_i)

            if i < n_rows - 1:
                ret_i = op_arr[i + 1] / op_arr[i] - 1.0
                gross_i = float(np.sum(active_w * ret_i))
                net_i = gross_i - cost_i
                denom = 1.0 + gross_i
                cur_w = (active_w * (1.0 + ret_i) / denom) if abs(denom) > 1e-12 else active_w
            else:
                net_i = -cost_i
                cur_w = np.zeros(n_cols, dtype=float)

            prev_target = target_i
            nets[i] = net_i
            turnovers[i] = float(np.sum(trade_w))
            costs[i] = cost_i

        s = pd.Series(nets[1:], index=opens.index[1:])
        return s, float(np.mean(turnovers[1:]) * 252.0), float(np.mean(costs[1:]) * 252.0 * 1e4)

    true_rebal_s, true_rebal_turn, true_rebal_cost_bps = _run_drift_mode(rebalance_daily=True)
    drift_s, drift_turn, drift_cost_bps = _run_drift_mode(rebalance_daily=False)

    def _sr(s: pd.Series) -> float:
        sd = float(s.std(ddof=1))
        return float(s.mean() / sd * np.sqrt(252.0)) if sd > 1e-12 else 0.0

    t_sr = _sr(approx_path["net"])
    tr_sr = _sr(true_rebal_s)
    d_sr = _sr(drift_s)

    return {
        "approx_target_sharpe": t_sr,
        "true_daily_rebal_sharpe": tr_sr,
        "fixed_drift_sharpe": d_sr,
        "sharpe_diff_drift_vs_approx": d_sr - t_sr,
        "approx_annual_turnover": float(approx_path["turnover"].mean() * 252.0),
        "true_rebal_annual_turnover": true_rebal_turn,
        "drift_annual_turnover": drift_turn,
        "approx_annual_cost_bps": float(approx_path["total_cost"].mean() * 252.0 * 1e4),
        "true_rebal_annual_cost_bps": true_rebal_cost_bps,
        "drift_annual_cost_bps": drift_cost_bps,
    }
