"""
Mathematical causality, zero-leakage, and engine verification tests.

Run with:
    pytest tests/test_no_lookahead.py -v
"""

import numpy as np
import pandas as pd
import pytest

from src.backtest.diagnostics import DSRReport, OverfittingDiagnostics
from src.backtest.engine import BacktestEngine
from src.backtest.tearsheet import TearsheetGenerator
from src.ccfa_strategy import CCFAStrategy
from src.config import BacktestConfig
from src.data.market_data import compute_next_open_returns
from src.strategy import BaseStrategy, ExampleSMACrossoverStrategy


@pytest.fixture
def config() -> BacktestConfig:
    return BacktestConfig(
        tickers=("SPY", "QQQ", "TLT"),
        benchmark_ticker="SPY",
        tx_cost_bps=10.0,
        oos_split_ratio=0.60,
        n_permutations=50,
        n_splits=4,
        purge_bars=4,
        embargo_bars=2,
    )


@pytest.fixture
def synthetic_market(config: BacktestConfig):
    """Generate 180 weeks of deterministic prices and next-open returns."""
    rng = np.random.default_rng(12345)
    dates = pd.date_range(start="2020-01-03", periods=180, freq="W-FRI")

    log_rets = rng.normal(loc=0.002, scale=0.02, size=(len(dates), len(config.tickers)))
    prices = pd.DataFrame(
        100.0 * np.exp(np.cumsum(log_rets, axis=0)),
        index=dates,
        columns=list(config.tickers),
    )
    next_open_returns = pd.DataFrame(
        rng.normal(loc=0.002, scale=0.02, size=(len(dates), len(config.tickers))),
        index=dates,
        columns=list(config.tickers),
    )
    return prices, next_open_returns


# ==========================================
# 1. CAUSALITY INVARIANCE PROOFS
# ==========================================
def test_strategy_future_shock_invariance(synthetic_market):
    """Mutating prices strictly after `t` must cause zero change in weights <= `t`."""
    prices, _ = synthetic_market
    strat = ExampleSMACrossoverStrategy(fast_window=10, slow_window=30, vol_window=20)

    base_weights = strat.generate_weights(prices)
    cutoff_idx = 120
    cutoff_dt = prices.index[cutoff_idx]

    shocked_prices = prices.copy()
    shocked_prices.iloc[cutoff_idx + 1 :] = 1e6

    shocked_weights = strat.generate_weights(shocked_prices)
    pd.testing.assert_frame_equal(
        base_weights.loc[:cutoff_dt],
        shocked_weights.loc[:cutoff_dt],
        atol=1e-12,
        rtol=0.0,
    )


def test_strategy_truncation_invariance(synthetic_market):
    """Running on `prices.loc[:t]` must match running on the full sample up to `t`."""
    prices, _ = synthetic_market
    strat = ExampleSMACrossoverStrategy(fast_window=10, slow_window=30, vol_window=20)

    full_weights = strat.generate_weights(prices)
    cutoff_idx = 130
    cutoff_dt = prices.index[cutoff_idx]

    trunc_weights = strat.generate_weights(prices.iloc[: cutoff_idx + 1])
    pd.testing.assert_frame_equal(
        full_weights.loc[:cutoff_dt],
        trunc_weights.loc[:cutoff_dt],
        atol=1e-12,
        rtol=0.0,
    )


# ==========================================
# 2. ORACLE TRAP (NEXT-OPEN EXECUTION)
# ==========================================
def test_oracle_trap_next_open_execution(config):
    """
    A sudden +50% intra-week jump prior to decision close `d_t` must yield 0%
    return on `d_{t-1}`; a signal firing at `d_t` enters strictly at the
    next trading Open after `d_t` and captures only Open_{t+1} -> Open_{t+2}.
    """
    fridays = pd.date_range("2022-01-07", periods=60, freq="W-FRI")
    bdays = pd.bdate_range(
        fridays[0] - pd.Timedelta(days=4), fridays[-1] + pd.Timedelta(days=10)
    )
    opens = pd.DataFrame(100.0, index=bdays, columns=["SPY"])

    t_idx = 40
    d_prev = fridays[t_idx - 1]
    d_curr = fridays[t_idx]
    d_next = fridays[t_idx + 1]

    mon_after_curr = bdays[bdays > d_curr][0]
    mon_after_next = bdays[bdays > d_next][0]
    opens.loc[mon_after_curr:, "SPY"] = 150.0  # +50% occurred BEFORE d_curr decision
    opens.loc[mon_after_next:, "SPY"] = 165.0  # +10% occurred AFTER d_curr decision

    next_open_rets = compute_next_open_returns(opens, fridays)

    # Strategy stays flat (0.0) up through d_prev, then goes 100% long at d_curr close
    weights = pd.DataFrame(0.0, index=fridays, columns=["SPY"])
    weights.loc[d_curr:, "SPY"] = 1.0

    results = BacktestEngine(config).run(weights, next_open_rets, benchmark_ticker="SPY")
    net_ret = results["net_returns"]

    # Prior bar (d_prev -> d_curr) held 0.0 weight, so it captures 0% of the +50% jump
    assert np.isclose(net_ret.loc[d_prev], 0.0, atol=1e-12)
    # Bar starting after d_curr captures +10% minus 10 bps turnover cost
    expected = 0.10 - (config.tx_cost_bps / 10000.0)
    assert np.isclose(net_ret.loc[d_curr], expected, atol=1e-12)


# ==========================================
# 3. BACKTEST ISOLATION & DOLLAR-NEUTRAL MATH
# ==========================================
def test_backtest_future_return_isolation(config, synthetic_market):
    """Mutating weights and returns after `t` must not alter net_returns <= `t`."""
    prices, next_open_returns = synthetic_market
    strat = ExampleSMACrossoverStrategy()
    engine = BacktestEngine(config)

    base_weights = strat.generate_weights(prices)
    base_res = engine.run(base_weights, next_open_returns)

    cutoff_idx = 110
    cutoff_dt = prices.index[cutoff_idx]

    shocked_prices = prices.copy()
    shocked_rets = next_open_returns.copy()
    shocked_prices.iloc[cutoff_idx + 1 :] = 1e5
    shocked_rets.iloc[cutoff_idx + 1 :] = -0.95

    shocked_weights = strat.generate_weights(shocked_prices)
    shocked_res = engine.run(shocked_weights, shocked_rets)

    pd.testing.assert_series_equal(
        base_res["net_returns"].loc[:cutoff_dt],
        shocked_res["net_returns"].loc[:cutoff_dt],
        atol=1e-12,
        rtol=0.0,
    )


def test_in_sample_metrics_isolated_from_oos_mutations(config, synthetic_market):
    """Mutating Out-of-Sample returns causes zero change to In-Sample metrics."""
    prices, next_open_returns = synthetic_market
    strat = ExampleSMACrossoverStrategy()
    engine = BacktestEngine(config)

    weights = strat.generate_weights(prices)
    base_res = engine.run(weights, next_open_returns)

    aligned_dates = base_res["dates"]
    split_idx = int(len(aligned_dates) * config.oos_split_ratio)
    oos_start = aligned_dates[split_idx]

    corrupted_rets = next_open_returns.copy()
    corrupted_rets.loc[oos_start:] = -0.50
    corrupted_res = engine.run(weights, corrupted_rets)

    assert base_res["is_metrics"] == corrupted_res["is_metrics"]


def test_dollar_neutral_ls_zero_beta(config):
    """When long and short legs move identically, dollar-neutral net return is 0% (no tx cost)."""
    dates = pd.date_range("2022-01-07", periods=6, freq="W-FRI")
    weights = pd.DataFrame({"A": 0.5, "B": -0.5}, index=dates)
    rets = pd.DataFrame({"A": [0.10, -0.05, 0.08, -0.04, 0.03, 0.01], "B": [0.10, -0.05, 0.08, -0.04, 0.03, 0.01]}, index=dates)

    zero_cost_cfg = BacktestConfig(tx_cost_bps=0.0, n_permutations=10, benchmark_ticker="A")
    res = BacktestEngine(zero_cost_cfg).run(weights, rets)
    assert np.allclose(res["net_returns"].values, 0.0, atol=1e-12)


# ==========================================
# 4. DIAGNOSTICS & TEARSHEET VERIFICATION
# ==========================================
def test_purged_wf_cv_dsr_and_tearsheet(config, synthetic_market, tmp_path):
    """Verify Purged WF CV purge/embargo gaps, DSR bounds, and HTML tearsheet output."""
    prices, next_open_returns = synthetic_market
    strat = ExampleSMACrossoverStrategy()
    diag = OverfittingDiagnostics(config)

    folds_df, cv_summary = diag.purged_walk_forward_cv(
        strategy=strat,
        prices=prices,
        next_open_returns=next_open_returns,
        n_splits=4,
        purge_bars=4,
        embargo_bars=2,
    )
    assert len(folds_df) == 4
    assert cv_summary["purge_bars"] == 4
    assert cv_summary["embargo_bars"] == 2

    aligned_idx = (
        strat.generate_weights(prices)
        .dropna()
        .index.intersection(next_open_returns.dropna().index)
    )
    for _, row in folds_df.iterrows():
        train_end_pos = aligned_idx.get_loc(pd.Timestamp(row["train_end"]))
        test_start_pos = aligned_idx.get_loc(pd.Timestamp(row["test_start"]))
        assert test_start_pos - train_end_pos == 5  # 4 purge bars + 1

    weights = strat.generate_weights(prices)
    results = BacktestEngine(config).run(weights, next_open_returns)
    dsr_1 = diag.deflated_sharpe_ratio(results["net_returns"], n_trials=1)
    dsr_20 = diag.deflated_sharpe_ratio(results["net_returns"], n_trials=20)
    assert isinstance(dsr_1, DSRReport)
    assert 0.0 <= dsr_1.deflated_sharpe_ratio <= 1.0
    assert dsr_20.deflated_sharpe_ratio <= dsr_1.deflated_sharpe_ratio

    out_html = tmp_path / "tearsheet.html"
    written = TearsheetGenerator(config).generate(
        results=results,
        strategy_name=strat.name,
        dsr_report=dsr_1,
        output_path=str(out_html),
        auto_open=False,
    )
    assert written == str(out_html.resolve())
    assert out_html.exists()
    assert "plotly" in out_html.read_text(encoding="utf-8").lower()


@pytest.mark.parametrize("with_ais", [False, True])
@pytest.mark.parametrize("fusion_mode", ["separate_z", "ais_only", "buoy_only"])
@pytest.mark.parametrize("strict_no_buoy_ffill", [False, True])
def test_ccfa_future_shock_and_truncation_invariance(with_ais, fusion_mode, strict_no_buoy_ffill):
    """Verify CCFAStrategy passes future-shock and truncation invariance across fusion & staleness modes."""
    rng = np.random.default_rng(77)
    dates = pd.date_range("2022-01-03", periods=150, freq="B")
    prices = pd.DataFrame(
        100.0 + rng.normal(0.0, 1.0, (len(dates), 3)),
        index=dates,
        columns=["FRO", "STNG", "USO"],
    )
    exog = pd.DataFrame(
        {
            "weather_raw": rng.uniform(5.0, 35.0, len(dates)),
            "article_count": rng.integers(5, 100, len(dates)).astype(float),
            "ovx": rng.uniform(20.0, 60.0, len(dates)),
        },
        index=dates,
    )
    if with_ais:
        exog["avg_sog"] = rng.uniform(8.0, 14.0, len(dates))
        exog["dwell_count"] = rng.integers(10, 60, len(dates)).astype(float)
        # Buoy age (mix of observed=0.0 and stale>0 days)
        ages = np.where((np.arange(len(dates)) % 4) == 0, 0.0, 2.0)
        exog["buoy_age_days"] = ages
        # Sparse real AIS columns (NaNs in early slice to mirror partial AIS coverage)
        ais_sog = pd.Series(rng.uniform(7.0, 13.0, len(dates)), index=dates)
        ais_dwell = pd.Series(rng.integers(5, 45, len(dates)).astype(float), index=dates)
        ais_sog.iloc[:30] = np.nan
        ais_dwell.iloc[:30] = np.nan
        exog["ais_avg_sog"] = ais_sog
        exog["ais_dwell_count"] = ais_dwell

    base_w = CCFAStrategy(
        exog_panel=exog,
        z_window=60,
        hold_bars=5,
        fusion_mode=fusion_mode,
        strict_no_buoy_ffill=strict_no_buoy_ffill,
    ).generate_weights(prices)

    cutoff_idx = 110
    cutoff_dt = dates[cutoff_idx]

    shocked_exog = exog.copy()
    shocked_exog.iloc[cutoff_idx + 1 :] = 9999.0
    shocked_prices = prices.copy()
    shocked_prices.iloc[cutoff_idx + 1 :] = 1e5

    shocked_w = CCFAStrategy(
        exog_panel=shocked_exog,
        z_window=60,
        hold_bars=5,
        fusion_mode=fusion_mode,
        strict_no_buoy_ffill=strict_no_buoy_ffill,
    ).generate_weights(shocked_prices)
    trunc_w = CCFAStrategy(
        exog_panel=exog.iloc[: cutoff_idx + 1],
        z_window=60,
        hold_bars=5,
        fusion_mode=fusion_mode,
        strict_no_buoy_ffill=strict_no_buoy_ffill,
    ).generate_weights(prices.iloc[: cutoff_idx + 1])

    pd.testing.assert_frame_equal(base_w.loc[:cutoff_dt], shocked_w.loc[:cutoff_dt], atol=1e-12, rtol=0.0)
    pd.testing.assert_frame_equal(base_w.loc[:cutoff_dt], trunc_w.loc[:cutoff_dt], atol=1e-12, rtol=0.0)
    assert (base_w.abs().sum(axis=1) <= 1.0 + 1e-12).all()
