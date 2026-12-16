"""Mandatory Phase 0 regression tests for CCFA V2.1 accounting and execution integrity."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scripts.run_ccfa_v2_research import admit_sleeves_on_training
from src.ccfa_v2.diagnostics import (
    _episode_nets,
    expanding_window_walk_forward,
    horizon_book_returns,
    nonoverlapping_events,
    summarize,
)
from src.ccfa_v2.execution import build_trade_ledger, count_portfolio_events, evaluate_strategy
from src.ccfa_v2_1.alpha_decay import build_causal_signal_quality_features
from src.ccfa_v2_1.challengers import CHALLENGER_SPECS, run_challenger
from src.ccfa_v2_1.relative_value import causal_rolling_ols_spread, generate_rv_weights

REPO_ROOT = Path(__file__).resolve().parents[1]
PROTECTED_PRODUCTION_PATHS = {
    "scripts/paper_trade_us_gulf.py",
    "src/ccfa_strategy.py",
    "run_ccfa.py",
    "main.py",
    "src/config.py",
    "src/strategy.py",
    "reports/paper_status.md",
}
PROTECTED_PREFIXES = (
    "src/backtest/",
    "infra/",
    "data/",
    "outputs/ccfa_v2/",
)


def _flat_opens(n: int = 8) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-02", periods=n)
    return pd.DataFrame(
        {"FRO": np.full(n, 25.0), "STNG": np.full(n, 50.0), "USO": np.full(n, 70.0)},
        index=idx,
    )


def _synthetic_scores(n: int = 80, seed: int = 19) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-02", periods=n)
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        {
            "news_z": rng.normal(0.5, 1.3, n),
            "buoy_phys_z": rng.normal(0.0, 1.0, n),
            "buoy_staleness_days": 0,
            "news_ok": True,
        },
        index=idx,
    )


def test_zero_price_fade_round_trip_loses_30_bps():
    opens = _flat_opens(8)
    weights = pd.DataFrame(0.0, index=opens.index, columns=["FRO", "STNG", "USO"])
    weights.iloc[1] = [0.5, 0.0, -0.5]
    path = evaluate_strategy(weights, opens)
    ledger = build_trade_ledger(weights, opens, path=path)
    stats = summarize(path, ledger=ledger)

    assert np.isclose(path["cost"].sum(), 0.0030)
    assert np.isclose(path["equity"].iloc[-1] - 1.0, -0.0030, atol=1e-5)
    assert np.isclose(ledger.loc[0, "transaction_cost"], 0.0030)
    assert np.isclose(ledger.loc[0, "net_pnl"], -0.0030, atol=1e-5)
    assert np.isclose(stats["expectancy"], -0.0030, atol=1e-5)


def test_zero_price_friction_round_trip_loses_50_bps():
    opens = _flat_opens(8)
    weights = pd.DataFrame(0.0, index=opens.index, columns=["FRO", "STNG", "USO"])
    weights.iloc[1] = [0.5, 0.5, 0.0]
    path = evaluate_strategy(weights, opens)
    ledger = build_trade_ledger(weights, opens, path=path)
    stats = summarize(path, ledger=ledger)

    assert np.isclose(path["cost"].sum(), 0.0050)
    assert np.isclose(path["equity"].iloc[-1] - 1.0, -0.0050, atol=1e-5)
    assert np.isclose(ledger.loc[0, "transaction_cost"], 0.0050)
    assert np.isclose(ledger.loc[0, "net_pnl"], -0.0050, atol=1e-5)
    assert np.isclose(stats["expectancy"], -0.0050, atol=1e-5)


def test_episode_expectancy_includes_exit_costs():
    opens = _flat_opens(10)
    weights = pd.DataFrame(0.0, index=opens.index, columns=["FRO", "STNG", "USO"])
    weights.iloc[1:4] = [0.5, 0.0, -0.5]
    path = evaluate_strategy(weights, opens)
    ep_nets = _episode_nets(path)
    stats = summarize(path)
    assert len(ep_nets) == 1
    assert np.isclose(ep_nets[0], -0.0030, atol=1e-5)
    assert np.isclose(stats["expectancy"], ep_nets[0])


def test_terminal_liquidation_charged_exactly_once():
    opens = _flat_opens(6)
    # Held through last settled session (iloc[-3], since evaluate_strategy uses iloc[:-2])
    weights = pd.DataFrame([[0.5, 0.0, -0.5]] * len(opens), index=opens.index, columns=["FRO", "STNG", "USO"])
    path = evaluate_strategy(weights, opens)
    ledger = build_trade_ledger(weights, opens, path=path)
    ep_nets = _episode_nets(path)

    assert len(ledger) == 1
    assert ledger.loc[0, "exit_reason"] == "terminal_liquidation"
    assert np.isclose(path["cost"].sum(), 0.0030)
    assert np.isclose(ledger.loc[0, "transaction_cost"], 0.0030)
    assert np.isclose(ep_nets[0], ledger.loc[0, "net_pnl"])
    assert np.isclose(ledger.loc[0, "net_pnl"], -0.0030, atol=1e-5)


def test_friday_to_monday_is_one_trading_session():
    sessions = pd.bdate_range("2024-01-05", periods=10)  # Starts on Friday 2024-01-05, next is Monday 2024-01-08
    assert sessions[0].day_name() == "Friday"
    assert sessions[1].day_name() == "Monday"
    dates = pd.DatetimeIndex([sessions[0], sessions[1], sessions[2]])

    kept_h2 = nonoverlapping_events(dates, sessions, horizon=2)
    assert list(kept_h2) == [sessions[0], sessions[2]]

    kept_h1 = nonoverlapping_events(dates, sessions, horizon=1)
    assert list(kept_h1) == [sessions[0], sessions[1], sessions[2]]


def test_missing_future_prices_never_create_event_observations():
    opens = _flat_opens(6)
    book = {"FRO": 0.5, "STNG": 0.0, "USO": -0.5}
    gross = horizon_book_returns(opens, book, horizon=2)
    # Last (1 + horizon) = 3 rows cannot have open[t+1+2]
    assert gross.iloc[-3:].isna().all()
    assert gross.iloc[:-3].notna().all()

    opens_nan = opens.copy()
    opens_nan.loc[opens_nan.index[3], "USO"] = np.nan
    gross_nan = horizon_book_returns(opens_nan, book, horizon=1)
    # Row 1 needs open[2] and open[3]; row 2 needs open[3] and open[4]. Both must be NaN, never 0.0.
    assert pd.isna(gross_nan.iloc[1])
    assert pd.isna(gross_nan.iloc[2])


def test_no_future_data_affects_previous_signals():
    scores = _synthetic_scores(80)
    shocked = scores.copy()
    shocked.iloc[-10:, shocked.columns.get_loc("news_z")] += 8.0
    shocked.iloc[-10:, shocked.columns.get_loc("buoy_phys_z")] += 8.0

    for spec in CHALLENGER_SPECS:
        w_base, _ = run_challenger(scores, spec)
        w_shock, _ = run_challenger(shocked, spec)
        pd.testing.assert_frame_equal(w_base.iloc[:-10], w_shock.iloc[:-10])


def test_changing_test_returns_cannot_change_training_selections():
    n = 260
    idx = pd.bdate_range("2024-01-02", periods=n)
    rng = np.random.default_rng(42)
    opens_a = pd.DataFrame(
        {
            "FRO": 20.0 * np.cumprod(1.0 + rng.normal(0.001, 0.01, n)),
            "STNG": 50.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.01, n)),
            "USO": 70.0 * np.cumprod(1.0 + rng.normal(0.0, 0.01, n)),
        },
        index=idx,
    )
    opens_b = opens_a.copy()
    # Perturb the final 40% test region violently.
    cut = int(n * 0.60)
    opens_b.iloc[cut:] = opens_b.iloc[cut:] * 3.0
    scores = _synthetic_scores(n, seed=7)

    sleeves = {spec.name: run_challenger(scores, spec)[0] for spec in CHALLENGER_SPECS[:3]}
    adm_a = admit_sleeves_on_training(sleeves, opens_a.iloc[:cut], min_entries=1)
    adm_b = admit_sleeves_on_training(sleeves, opens_b.iloc[:cut], min_entries=1)
    assert adm_a == adm_b

    def _build(sc: pd.DataFrame, op: pd.DataFrame) -> dict[str, pd.DataFrame]:
        return {spec.name: run_challenger(sc, spec)[0].reindex(op.index).fillna(0.0) for spec in CHALLENGER_SPECS[:3]}

    def _select(train_stats: dict[str, dict], _: pd.DataFrame) -> str:
        return max(train_stats, key=lambda k: train_stats[k]["sharpe_net"])

    cv_a = expanding_window_walk_forward(
        opens_a, scores, _build, _select, evaluate_strategy, n_splits=2, purge_bars=5, embargo_bars=2, min_train_bars=120
    )
    # Perturb ONLY the last fold's test opens; fold 1 training and selection must remain identical,
    # and fold 2 selection (which only uses train up to fold 2 start - purge) must also stay identical if we only shock fold 2 test!
    fold2_start = pd.Timestamp(cv_a.iloc[1]["test_start"])
    opens_c = opens_a.copy()
    opens_c.loc[fold2_start:, "FRO"] *= 0.25
    cv_c = expanding_window_walk_forward(
        opens_c, scores, _build, _select, evaluate_strategy, n_splits=2, purge_bars=5, embargo_bars=2, min_train_bars=120
    )
    assert list(cv_a["selected"]) == list(cv_c["selected"])


def test_missing_news_cannot_trigger_a_trade():
    scores = _synthetic_scores(60)
    scores["news_ok"] = False
    scores["news_z"] = 5.0
    scores["buoy_phys_z"] = 5.0

    for spec in CHALLENGER_SPECS:
        w, meta = run_challenger(scores, spec)
        assert (w == 0.0).all().all()
        assert not meta["signal_trigger"].any()

    scores2 = _synthetic_scores(60)
    scores2["news_z"] = np.nan
    scores2["buoy_phys_z"] = 5.0
    for spec in CHALLENGER_SPECS:
        w, _ = run_challenger(scores2, spec)
        assert (w == 0.0).all().all()


def test_same_day_reruns_are_idempotent():
    scores = _synthetic_scores(100)
    opens = _flat_opens(100)
    for spec in CHALLENGER_SPECS:
        w1, m1 = run_challenger(scores, spec)
        w2, m2 = run_challenger(scores, spec)
        p1 = evaluate_strategy(w1, opens)
        p2 = evaluate_strategy(w2, opens)
        pd.testing.assert_frame_equal(w1, w2)
        pd.testing.assert_frame_equal(m1, m2)
        pd.testing.assert_frame_equal(p1, p2)


def test_event_counting_separates_event_types():
    opens = _flat_opens(12)
    weights = pd.DataFrame(0.0, index=opens.index, columns=["FRO", "STNG", "USO"])
    weights.iloc[1] = [0.5, 0.0, -0.5]
    weights.iloc[2] = [0.25, 0.0, -0.25]  # rebalance
    weights.iloc[3] = [-0.5, 0.0, 0.5]   # direction change
    path = evaluate_strategy(weights, opens)
    ledger = build_trade_ledger(weights, opens, path=path)
    counts = count_portfolio_events(weights, path, ledger=ledger)
    assert counts["entries_from_flat"] == 1
    assert counts["rebalances"] == 1
    assert counts["direction_changes"] == 1
    assert counts["completed_episodes"] == 1
    assert counts["ticker_executions"] > counts["completed_episodes"]


def test_no_production_files_modified():
    proc = subprocess.run(
        ["git", "diff", "--name-only", "edf6457"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    changed = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    for path in changed:
        assert path not in PROTECTED_PRODUCTION_PATHS, f"Protected production file modified: {path}"
        for prefix in PROTECTED_PREFIXES:
            assert not path.startswith(prefix), f"Protected production prefix modified: {path}"


def test_signal_quality_and_rv_causality():
    n = 120
    idx = pd.bdate_range("2024-01-02", periods=n)
    rng = np.random.default_rng(77)
    closes = pd.DataFrame(
        {
            "FRO": 25.0 * np.cumprod(1.0 + rng.normal(0.0, 0.02, n)),
            "STNG": 50.0 * np.cumprod(1.0 + rng.normal(0.0, 0.02, n)),
            "DHT": 12.0 * np.cumprod(1.0 + rng.normal(0.0, 0.02, n)),
            "USO": 70.0 * np.cumprod(1.0 + rng.normal(0.0, 0.015, n)),
        },
        index=idx,
    )
    scores = _synthetic_scores(n, seed=77)
    scores.index = idx

    closes_shocked = closes.copy()
    closes_shocked.iloc[-10:] *= 5.0
    scores_shocked = scores.copy()
    scores_shocked.iloc[-10:, scores_shocked.columns.get_loc("news_z")] += 9.0

    f_base = build_causal_signal_quality_features(scores, closes)
    f_shock = build_causal_signal_quality_features(scores_shocked, closes_shocked)
    pd.testing.assert_frame_equal(f_base.iloc[:-10], f_shock.iloc[:-10])

    rv_base = causal_rolling_ols_spread(closes["FRO"], closes["DHT"], window=40, min_periods=30)
    rv_shock = causal_rolling_ols_spread(closes_shocked["FRO"], closes_shocked["DHT"], window=40, min_periods=30)
    pd.testing.assert_frame_equal(rv_base.iloc[:-10], rv_shock.iloc[:-10])

    w_base = generate_rv_weights(rv_base, "FRO", "DHT")
    w_shock = generate_rv_weights(rv_shock, "FRO", "DHT")
    pd.testing.assert_frame_equal(w_base.iloc[:-10], w_shock.iloc[:-10])


def test_short_borrow_cost_charged_accurately():
    opens = _flat_opens(10)
    weights = pd.DataFrame(0.0, index=opens.index, columns=["FRO", "USO"])
    weights.iloc[1:6] = [0.5, -0.5]  # 5 sessions with 0.50 short leg
    path = evaluate_strategy(
        weights,
        opens[["FRO", "USO"]],
        cost_bps={"FRO": 0.0, "USO": 0.0},
        borrow_bps_annual=252.0,  # 252 bps/yr = 0.01 bps/day -> 0.50 * 0.0001 = 0.00005/day
    )
    expected_total_borrow = 5 * 0.50 * (252.0 / 10_000.0 / 252.0)
    assert np.isclose(path["cost"].sum(), expected_total_borrow)
