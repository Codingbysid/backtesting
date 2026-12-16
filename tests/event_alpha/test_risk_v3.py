"""Causality and constraint tests for the V3 risk overlay. No production data."""

import numpy as np
import pandas as pd

from src.event_alpha.config import EventAlphaConfig
from src.event_alpha.risk import LotPlan, inverse_vol_weight, replay_lots, trailing_beta, trailing_vol


def _market(n=80, shock_at=70):
    idx = pd.bdate_range("2020-01-02", periods=n)
    rng = np.random.default_rng(3)
    rets = rng.normal(0.0005, 0.01, size=n)
    rets[shock_at:] += 0.02
    close = 100 * np.cumprod(1 + rets)
    open_ = close * 0.999
    opens = pd.DataFrame({"AAA": open_, "SPY": open_ * 1.01}, index=idx)
    closes = pd.DataFrame({"AAA": close, "SPY": close * 1.01}, index=idx)
    close_ret = closes.pct_change(fill_method=None)
    spy_open = opens["SPY"].shift(-1) / opens["SPY"] - 1.0
    sectors = pd.DataFrame({"Energy": close_ret["SPY"]}, index=idx)
    return opens, close_ret, spy_open, sectors


def test_trailing_vol_ignores_the_future():
    _, close_ret, _, _ = _market()
    shocked = close_ret.copy()
    shocked.iloc[-5:, shocked.columns.get_loc("AAA")] = 0.2
    left = trailing_vol(close_ret["AAA"], end=60)
    right = trailing_vol(shocked["AAA"], end=60)
    assert np.isclose(left, right)


def test_beta_ignores_the_future():
    _, close_ret, _, _ = _market()
    shocked = close_ret.copy()
    shocked.iloc[-3:, 0] = 0.3
    assert np.isclose(
        trailing_beta(close_ret["AAA"], close_ret["SPY"], 50),
        trailing_beta(shocked["AAA"], shocked["SPY"], 50),
    )


def test_inverse_vol_is_capped_and_finite():
    assert inverse_vol_weight(0.50, 0.08) < inverse_vol_weight(0.15, 0.08)
    assert inverse_vol_weight(0.01, 0.08) <= 0.10
    assert np.isfinite(inverse_vol_weight(float("nan"), 0.08))


def test_hedge_keeps_gross_at_or_below_one_and_is_not_an_entry():
    opens, close_ret, spy_open, sectors = _market(n=90)
    plans = [
        LotPlan("T1", "S2", "AAA", "Energy", 40, 55, 0.05),
        LotPlan("T2", "S2", "AAA", "Energy", 48, 60, 0.05),
    ]
    out = replay_lots(
        plans, opens, close_ret, spy_open, sectors, "control", EventAlphaConfig(),
        hedge_fraction=1.0,
    )
    assert out["daily"]["gross_exposure"].max() <= 1.0 + 1e-8
    assert out["funded"] == 2
    assert out["trades"]["trade_id"].is_unique


def test_round_trip_cost_matches_weight_times_thirty_bps():
    idx = pd.bdate_range("2020-01-02", periods=10)
    opens = pd.DataFrame({"AAA": np.linspace(10, 11, 10), "SPY": np.linspace(100, 101, 10)}, index=idx)
    close_ret = opens.pct_change(fill_method=None)
    spy_open = opens["SPY"].shift(-1) / opens["SPY"] - 1.0
    sectors = pd.DataFrame({"Energy": close_ret["SPY"]}, index=idx)
    plans = [LotPlan("T1", "S1", "AAA", "Energy", 2, 5, 0.10)]
    out = replay_lots(plans, opens, close_ret, spy_open, sectors, "control", EventAlphaConfig())
    # Entry bar 2 and exit bar 5 each charge 0.10 * 15 bps.
    assert np.isclose(out["daily"]["cost_ret"].iloc[2], 0.10 * 0.0015)
    assert np.isclose(out["daily"]["cost_ret"].iloc[5], 0.10 * 0.0015)
