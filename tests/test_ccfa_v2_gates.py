"""Adaptive gates must ignore today and must not treat a dead news feed as zero."""

import numpy as np
import pandas as pd

from src.ccfa_v2.adaptive_gates import shadow_targets
from src.ccfa_v2.features import build_features, causal_quantile


def _scores(n=140, news=None, buoy=None, news_ok=None, stale=0):
    idx = pd.bdate_range("2024-01-02", periods=n)
    frame = pd.DataFrame(
        {
            "news_z": np.linspace(-1, 2, n) if news is None else news,
            "buoy_phys_z": np.zeros(n) if buoy is None else buoy,
            "buoy_staleness_days": stale,
            "news_ok": True if news_ok is None else news_ok,
        },
        index=idx,
    )
    return frame


def test_quantile_excludes_today():
    series = pd.Series(range(120), dtype=float)
    cut = causal_quantile(series, 0.65, window=20, min_periods=10)
    # The cut on day 30 uses observations 10..29 (shift then rolling), not day 30.
    window = series.iloc[10:30]
    assert np.isclose(cut.iloc[30], window.quantile(0.65))
    assert cut.iloc[30] != series.iloc[10:31].quantile(0.65) or series.iloc[30] == series.iloc[29]


def test_missing_news_does_not_fade():
    frame = _scores()
    frame.loc[frame.index[-1], "news_ok"] = False
    frame.loc[frame.index[-1], "news_z"] = 0.0
    weights = shadow_targets(frame, q=0.55, hold=1)
    assert weights.iloc[-1].tolist() == [0.0, 0.0, 0.0]


def test_friction_beats_fade_on_the_same_day():
    frame = _scores(buoy=np.full(140, 2.0), news=np.full(140, 2.0))
    weights = shadow_targets(frame, q=0.55, hold=1)
    assert weights.iloc[-1].tolist() == [0.5, 0.5, 0.0]


def test_hold_does_not_flip_midway():
    frame = _scores()
    frame["news_z"] = 0.0
    frame.loc[frame.index[120], "news_z"] = 5.0
    frame.loc[frame.index[121] :, "news_z"] = -5.0
    weights = shadow_targets(frame, q=0.50, hold=2)
    assert weights.iloc[120]["FRO"] == 0.5
    assert weights.iloc[121]["FRO"] == 0.5
    assert weights.iloc[122]["FRO"] == 0.0


def test_features_keep_unknown_news_missing():
    frame = _scores()
    frame["news_ok"] = False
    features = build_features(frame)
    assert features["news_z"].isna().all()
    assert not features["news_known"].any()
