"""V5 causality, date-added eligibility, earnings timing, and residual gross cap."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha.config import EventAlphaConfig
from src.event_alpha.risk import LotPlan
from src.event_alpha_v5.data import apply_date_added_filter
from src.event_alpha_v5.residual import replay_sector_residual
from src.event_alpha_v5.signals import generate_s2_earnings_events, generate_s4_mom_pullback_events


def _panels(n_bars: int = 260, seed: int = 3) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2020-01-02", periods=n_bars)
    tickers = ["AAA", "BBB", "CCC", "DDD"]
    cols = tickers + ["XLK", "SPY"]
    close = {}
    open_ = {}
    high = {}
    low = {}
    vol = {}
    for col in cols:
        rets = rng.normal(0.0004, 0.015, size=n_bars)
        cl = 50.0 * np.exp(np.cumsum(rets))
        op = np.concatenate([[50.0], cl[:-1]])
        close[col] = cl
        open_[col] = op
        high[col] = np.maximum(op, cl) * 1.01
        low[col] = np.minimum(op, cl) * 0.99
        vol[col] = rng.uniform(2_000_000, 4_000_000, size=n_bars)
    cl_df = pd.DataFrame(close, index=dates)
    return {
        "open": pd.DataFrame(open_, index=dates),
        "close": cl_df,
        "high": pd.DataFrame(high, index=dates),
        "low": pd.DataFrame(low, index=dates),
        "volume": pd.DataFrame(vol, index=dates),
        "eligible": pd.DataFrame(True, index=dates, columns=tickers),
    }


def test_date_added_filter_blocks_pre_membership() -> None:
    panels = _panels()
    universe = pd.DataFrame(
        {
            "ticker": ["AAA", "BBB"],
            "date_added": [pd.Timestamp("2020-06-01"), pd.NaT],
        }
    )
    filtered = apply_date_added_filter(panels["eligible"], universe)
    assert not bool(filtered.loc[filtered.index < pd.Timestamp("2020-06-01"), "AAA"].any())
    assert bool(filtered.loc[filtered.index >= pd.Timestamp("2020-06-01"), "AAA"].all())
    assert bool(filtered["BBB"].all())


def test_earnings_signal_uses_only_signal_day_reaction() -> None:
    panels = _panels(n_bars=80, seed=9)
    # Force a +3% close-to-close move on day 40 for AAA and a -1% move on day 50.
    d40 = panels["close"].index[40]
    d50 = panels["close"].index[50]
    prev40 = panels["close"].index[39]
    prev50 = panels["close"].index[49]
    panels["close"].loc[d40, "AAA"] = float(panels["close"].loc[prev40, "AAA"]) * 1.03
    panels["close"].loc[d50, "AAA"] = float(panels["close"].loc[prev50, "AAA"]) * 0.99
    earnings = pd.DataFrame(
        {
            "ticker": ["AAA", "AAA"],
            "signal_date": [d40, d50],
            "ACCESSION_NUMBER": ["a", "b"],
        }
    )
    mapping = {"AAA": "Technology", "BBB": "Technology", "CCC": "Technology", "DDD": "Technology"}
    events = generate_s2_earnings_events(panels, earnings, mapping, min_reaction=0.02, hold_bars=20)
    assert len(events) == 1
    assert events[0].ticker == "AAA"
    assert pd.Timestamp(events[0].signal_date) == d40

    mutated = {k: v.copy() for k, v in panels.items()}
    mutated["close"].iloc[41:] = mutated["close"].iloc[41:] * 1.5
    events_mut = generate_s2_earnings_events(mutated, earnings, mapping, min_reaction=0.02, hold_bars=20)
    assert [(e.ticker, e.signal_date) for e in events] == [(e.ticker, e.signal_date) for e in events_mut]


def test_s4_future_shock_invariance_with_custom_sector_map() -> None:
    panels = _panels(n_bars=280, seed=4)
    mapping = {"AAA": "Technology", "BBB": "Technology", "CCC": "Technology", "DDD": "Technology"}
    cutoff = panels["close"].index[220]
    base = [e for e in generate_s4_mom_pullback_events(panels, mapping) if e.signal_date <= cutoff]
    shocked = {k: v.copy() for k, v in panels.items()}
    shocked["close"].loc[shocked["close"].index > cutoff] *= 2.2
    shocked["open"].loc[shocked["open"].index > cutoff] *= 2.2
    mut = [e for e in generate_s4_mom_pullback_events(shocked, mapping) if e.signal_date <= cutoff]
    assert [(e.ticker, str(e.signal_date.date()), e.sleeve) for e in base] == [
        (e.ticker, str(e.signal_date.date()), e.sleeve) for e in mut
    ]


def test_residual_overlay_respects_gross_cap() -> None:
    panels = _panels(n_bars=90, seed=5)
    cfg = EventAlphaConfig()
    plans = [
        LotPlan("t1", "S4", "AAA", "Technology", 25, 45, 0.10),
        LotPlan("t2", "S4", "BBB", "Technology", 26, 46, 0.10),
        LotPlan("t3", "S1", "CCC", "Technology", 30, 70, 0.10),
    ]
    rep = replay_sector_residual(plans, panels["open"], cfg, vol_target=0.08)
    assert float(rep["daily"]["gross_exposure"].max()) <= cfg.max_gross_exposure + 1e-6
    assert int(rep["funded"]) >= 1
