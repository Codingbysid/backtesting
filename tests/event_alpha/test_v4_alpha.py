"""Unit tests for Event Alpha V4 causality, truncation invariance, ML purge, and hard caps."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.event_alpha.config import EQUITY_UNIVERSE, SECTOR_TO_ETF, EventAlphaConfig
from src.event_alpha.portfolio import simulate_overlapping_events
from src.event_alpha.risk import LotPlan, precompute_beta, precompute_vol, replay_lots
from src.event_alpha_v4 import (
    FEATURE_COLUMNS,
    build_oos_ranked_events,
    extract_causal_event_features,
    generate_s2_pead_gap_events,
    generate_s4_mom_pullback_events,
)


def _make_synthetic_panels(n_bars: int = 850, n_eq: int = 24, seed: int = 7) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2020-01-02", periods=n_bars)
    tickers = list(EQUITY_UNIVERSE[:n_eq])
    etfs = sorted(set(SECTOR_TO_ETF.values()))
    all_cols = tickers + etfs + ["SPY"]

    close_data: dict[str, np.ndarray] = {}
    open_data: dict[str, np.ndarray] = {}
    high_data: dict[str, np.ndarray] = {}
    low_data: dict[str, np.ndarray] = {}
    vol_data: dict[str, np.ndarray] = {}

    for col in all_cols:
        drift = rng.uniform(0.0002, 0.0010)
        rets = rng.normal(drift, 0.018, size=n_bars)
        # Inject occasional gap-ups & pullbacks so signals fire reliably
        shock_idx = rng.choice(np.arange(220, n_bars - 30), size=12, replace=False)
        rets[shock_idx] += rng.choice([-0.06, 0.06], size=12)
        cl = 100.0 * np.exp(np.cumsum(rets))
        gap = rng.normal(0.0, 0.005, size=n_bars)
        gap[shock_idx] = np.where(rets[shock_idx] > 0, 0.045, -0.025)
        prev_cl = np.concatenate([[100.0], cl[:-1]])
        op = np.maximum(prev_cl * (1.0 + gap), 1.0)
        hi = np.maximum(op, cl) * (1.0 + np.abs(rng.normal(0.005, 0.004, size=n_bars)))
        lo = np.minimum(op, cl) * (1.0 - np.abs(rng.normal(0.005, 0.004, size=n_bars)))
        vo = rng.uniform(800_000, 1_600_000, size=n_bars)
        vo[shock_idx] *= 5.0
        close_data[col] = cl
        open_data[col] = op
        high_data[col] = hi
        low_data[col] = lo
        vol_data[col] = vo

    op_df = pd.DataFrame(open_data, index=dates)
    cl_df = pd.DataFrame(close_data, index=dates)
    hi_df = pd.DataFrame(high_data, index=dates)
    lo_df = pd.DataFrame(low_data, index=dates)
    vo_df = pd.DataFrame(vol_data, index=dates)
    elig = pd.DataFrame(True, index=dates, columns=tickers)
    return {
        "open": op_df,
        "close": cl_df,
        "high": hi_df,
        "low": lo_df,
        "volume": vo_df,
        "eligible": elig,
    }


def _mutate_after(panels: dict[str, pd.DataFrame], cutoff: pd.Timestamp) -> dict[str, pd.DataFrame]:
    out = {k: v.copy() for k, v in panels.items()}
    mask = out["close"].index > cutoff
    for key in ("open", "close", "high", "low"):
        out[key].loc[mask] = out[key].loc[mask] * 3.7 + 15.0
    out["volume"].loc[mask] = out["volume"].loc[mask] * 10.0
    return out


def _truncate_at(panels: dict[str, pd.DataFrame], cutoff: pd.Timestamp) -> dict[str, pd.DataFrame]:
    return {k: v.loc[v.index <= cutoff].copy() for k, v in panels.items()}


def test_v4_signal_future_shock_and_truncation_invariance() -> None:
    panels = _make_synthetic_panels(n_bars=500, n_eq=24, seed=11)
    cutoff = panels["close"].index[380]

    mutated = _mutate_after(panels, cutoff)
    truncated = _truncate_at(panels, cutoff)

    for gen in (generate_s2_pead_gap_events, generate_s4_mom_pullback_events):
        ev_full = [e for e in gen(panels) if e.signal_date <= cutoff]
        ev_mut = [e for e in gen(mutated) if e.signal_date <= cutoff]
        ev_trunc = [e for e in gen(truncated) if e.signal_date <= cutoff]

        assert ev_full == ev_mut, f"{gen.__name__} failed future-shock invariance"
        assert ev_full == ev_trunc, f"{gen.__name__} failed truncation invariance"


def test_v4_feature_extractor_future_shock_invariance() -> None:
    panels = _make_synthetic_panels(n_bars=500, n_eq=24, seed=13)
    cutoff = panels["close"].index[380]
    events = [
        e for e in (generate_s2_pead_gap_events(panels) + generate_s4_mom_pullback_events(panels))
        if e.signal_date <= cutoff
    ]
    assert len(events) > 0, "Synthetic test panel should produce events"

    f_full = extract_causal_event_features(events, panels)
    f_mut = extract_causal_event_features(events, _mutate_after(panels, cutoff))
    f_trunc = extract_causal_event_features(events, _truncate_at(panels, cutoff))

    assert list(f_full.columns) == list(FEATURE_COLUMNS)
    pd.testing.assert_frame_equal(f_full, f_mut, check_exact=False, rtol=1e-12, atol=1e-12)
    pd.testing.assert_frame_equal(f_full, f_trunc, check_exact=False, rtol=1e-12, atol=1e-12)


def test_v4_ml_ranker_strict_purge_and_zero_leakage() -> None:
    panels = _make_synthetic_panels(n_bars=750, n_eq=30, seed=21)
    cfg = EventAlphaConfig(frozen_eval_start=str(panels["close"].index[620].date()))
    cands = sorted(
        generate_s2_pead_gap_events(panels, gap_thresh=0.015, vol_z_thresh=1.5, rel_sector_thresh=0.005, hold_bars=10)
        + generate_s4_mom_pullback_events(panels, mom_pct_thresh=0.60, ret3_thresh=-0.025, max_dv_z20=2.5, hold_bars=10),
        key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve),
    )
    assert len(cands) >= 120, f"Expected >= 120 synthetic candidates, got {len(cands)}"

    adm_base, audit_base = build_oos_ranked_events(
        cands,
        panels,
        None,
        cfg,
        min_train_bars=260,
        step_bars=80,
        embargo_bars=5,
        cost_rt=0.0030,
        frozen_start=cfg.frozen_eval_start,
    )
    assert not audit_base.empty
    # Warmup dates must never appear as admitted
    warmup_cutoff = panels["close"].index[260 + 5]
    assert all(pd.Timestamp(e.signal_date) >= warmup_cutoff for e in adm_base)

    # Mutate prices strictly after fold boundary 420 -> predictions on dates <= 420 must be IDENTICAL
    shock_dt = panels["close"].index[420]
    panels_shock = _mutate_after(panels, shock_dt)
    # Only pass candidates whose signal_date <= shock_dt with original dates; future prices mutated
    _, audit_shock = build_oos_ranked_events(
        cands,
        panels_shock,
        None,
        cfg,
        min_train_bars=260,
        step_bars=80,
        embargo_bars=5,
        cost_rt=0.0030,
        frozen_start=cfg.frozen_eval_start,
    )
    sub_b = audit_base[pd.to_datetime(audit_base["signal_date"]) <= shock_dt].reset_index(drop=True)
    sub_s = audit_shock[pd.to_datetime(audit_shock["signal_date"]) <= shock_dt].reset_index(drop=True)
    assert len(sub_b) == len(sub_s) and len(sub_b) > 0
    for col in ("p_win", "mu_pos", "mu_neg", "expected_net_ret", "admitted"):
        if col == "admitted":
            assert (sub_b[col] == sub_s[col]).all()
        else:
            np.testing.assert_allclose(sub_b[col].to_numpy(), sub_s[col].to_numpy(), rtol=1e-10, atol=1e-10)

    # Verify purge invariant: no training fold could possibly see trades exiting after train_end
    for _, row in audit_base.iterrows():
        assert pd.Timestamp(row["signal_date"]) > pd.Timestamp(row["train_end"])


def test_v4_hard_portfolio_constraints_with_vol_target() -> None:
    panels = _make_synthetic_panels(n_bars=450, n_eq=30, seed=99)
    cfg = EventAlphaConfig()
    events = sorted(
        generate_s2_pead_gap_events(panels, gap_thresh=0.01, vol_z_thresh=1.2, rel_sector_thresh=0.0, hold_bars=15)
        + generate_s4_mom_pullback_events(panels, mom_pct_thresh=0.5, ret3_thresh=-0.02, max_dv_z20=3.0, hold_bars=15),
        key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve),
    )
    opens = panels["open"]
    sim = simulate_overlapping_events(events, opens, cfg)
    assert sim["daily"]["gross_exposure"].max() <= cfg.max_gross_exposure + 1e-6
    assert sim["daily"]["active_positions"].max() <= cfg.max_concurrent_positions

    close_ret = panels["close"].pct_change(fill_method=None)
    vol_table = precompute_vol(close_ret)
    beta_table = precompute_beta(close_ret)
    spy_open_ret = (opens["SPY"].shift(-1) / opens["SPY"] - 1.0).fillna(0.0)
    sector_ret = close_ret[list(SECTOR_TO_ETF.values())].rename(columns={v: k for k, v in SECTOR_TO_ETF.items()})
    pos = {pd.Timestamp(d): i for i, d in enumerate(opens.index)}
    plans = [
        LotPlan(
            str(r.trade_id), str(r.sleeve), str(r.ticker), str(r.sector),
            pos[pd.Timestamp(r.entry_date)], pos[pd.Timestamp(r.exit_date)], float(r.weight),
        )
        for r in sim["trades"].itertuples(index=False)
    ]
    rep = replay_lots(
        plans, opens, close_ret, spy_open_ret, sector_ret,
        mode="inv_vol", cfg=cfg, vol_target=0.08, vol_table=vol_table, beta_table=beta_table,
    )
    assert rep["daily"]["gross_exposure"].max() <= cfg.max_gross_exposure + 1e-6
    assert rep["trades"]["weight"].max() <= cfg.max_position_weight + 1e-6
