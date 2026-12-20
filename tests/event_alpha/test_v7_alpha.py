"""V7 timestamp cutoff, trend causality, and allocation caps."""

from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from src.event_alpha_v7.allocate import combine_equal_risk, prioritize_s4, sleeve_risk_budget_returns
from src.event_alpha_v7.calendar import cutoff_et
from src.event_alpha_v7.timestamps import assign_exchange_signal_dates
from src.event_alpha_v7.trend import target_weights
from src.event_alpha.signals import EventCandidate

ET = ZoneInfo("America/New_York")


def test_early_close_cutoff_is_1245() -> None:
    assert cutoff_et(pd.Timestamp("2024-07-03")).hour == 12
    assert cutoff_et(pd.Timestamp("2024-07-03")).minute == 45
    assert cutoff_et(pd.Timestamp("2024-07-05")).hour == 15
    assert cutoff_et(pd.Timestamp("2024-07-05")).minute == 45


def test_after_early_close_filing_moves_to_next_session() -> None:
    calendar = pd.DatetimeIndex(["2024-07-03", "2024-07-05", "2024-07-08"])
    # 14:07 ET on the 2024-07-03 early close is after 12:45 and after the 13:00 close.
    acceptance = datetime(2024, 7, 3, 14, 7, tzinfo=ET).astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    raw = pd.DataFrame(
        {
            "ticker": ["ABBV"],
            "FILING_DATE": [pd.Timestamp("2024-07-03")],
            "acceptance_utc": [acceptance],
            "ACCESSION_NUMBER": ["x"],
        }
    )
    out = assign_exchange_signal_dates(raw, calendar)
    assert pd.Timestamp(out.loc[0, "signal_date"]) == pd.Timestamp("2024-07-05")


def test_regular_session_keeps_1545_cutoff() -> None:
    calendar = pd.DatetimeIndex(["2024-07-05", "2024-07-08"])
    acceptance = datetime(2024, 7, 5, 15, 30, tzinfo=ET).astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    raw = pd.DataFrame(
        {
            "ticker": ["ABBV"],
            "FILING_DATE": [pd.Timestamp("2024-07-05")],
            "acceptance_utc": [acceptance],
            "ACCESSION_NUMBER": ["y"],
        }
    )
    out = assign_exchange_signal_dates(raw, calendar)
    assert pd.Timestamp(out.loc[0, "signal_date"]) == pd.Timestamp("2024-07-05")


def test_trend_weights_ignore_future_prices() -> None:
    idx = pd.bdate_range("2020-01-02", periods=200)
    close = pd.DataFrame({t: np.linspace(100, 140, len(idx)) for t in ["TLT", "IEF", "GLD", "DBC", "UUP"]}, index=idx)
    base = target_weights(close, 180)
    shocked = close.copy()
    shocked.iloc[181:] *= 3
    assert target_weights(shocked, 180).equals(base)
    assert abs(float(base.sum()) - 1.0) < 1e-9 or float(base.sum()) == 0.0


def test_s4_priority_preserves_within_sleeve_order() -> None:
    dates = pd.Timestamp("2024-01-03")
    events = [
        EventCandidate("S2_earn_20d", "AAA", "Energy", dates, 20, 0.9, "a"),
        EventCandidate("S4_mom_pullback_20d", "BBB", "Energy", dates, 20, 1.1, "b"),
        EventCandidate("S4_mom_pullback_20d", "CCC", "Energy", dates, 20, 1.5, "c"),
        EventCandidate("S1_form4_cluster_60d", "DDD", "Energy", dates, 60, 4.0, "d"),
    ]
    ranked = sorted(prioritize_s4(events), key=lambda e: (-e.score, e.ticker))
    assert [e.ticker for e in ranked] == ["CCC", "BBB", "DDD", "AAA"]


def test_risk_budget_does_not_lever() -> None:
    idx = pd.bdate_range("2020-01-02", periods=120)
    rng = np.random.default_rng(1)
    sleeves = {name: pd.Series(rng.normal(0, 0.01, len(idx)), index=idx) for name in ["S1", "S2", "S4"]}
    combined = sleeve_risk_budget_returns(sleeves)
    left = combine_equal_risk(sleeves["S1"], sleeves["S4"])
    assert np.isfinite(combined).all() and np.isfinite(left).all()
    assert float(combined.abs().max()) < 0.2
