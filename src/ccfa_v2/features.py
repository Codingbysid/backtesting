"""Causal features. Today's row never enters its own threshold."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.ccfa_v2.config import PERCENTILE_MIN_PERIODS, PERCENTILE_WINDOW


def _finite(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)


def causal_quantile(
    series: pd.Series,
    q: float,
    window: int = PERCENTILE_WINDOW,
    min_periods: int = PERCENTILE_MIN_PERIODS,
) -> pd.Series:
    """Percentile of the previous `window` observations, excluding today."""
    if not 0.0 < q < 1.0:
        raise ValueError("q must be between 0 and 1")
    clean = _finite(series)
    return clean.shift(1).rolling(window, min_periods=min_periods).quantile(q)


def build_features(scores: pd.DataFrame) -> pd.DataFrame:
    """
    scores columns: news_z, buoy_phys_z, buoy_staleness_days, news_ok.
    news_ok False or missing keeps news_z missing. A dead news feed is not a zero.
    """
    out = pd.DataFrame(index=scores.index)
    news_ok = scores["news_ok"].eq(True).fillna(False) if "news_ok" in scores.columns else pd.Series(True, index=scores.index)
    out["news_z"] = _finite(scores["news_z"]).where(news_ok)
    out["buoy_phys_z"] = _finite(scores["buoy_phys_z"])
    out["buoy_staleness_days"] = pd.to_numeric(scores["buoy_staleness_days"], errors="coerce")
    out["news_percentile_65"] = causal_quantile(out["news_z"], 0.65)
    out["news_percentile_55"] = causal_quantile(out["news_z"], 0.55)
    out["buoy_percentile_80"] = causal_quantile(out["buoy_phys_z"], 0.80)
    out["news_change_1"] = out["news_z"].diff(1)
    out["news_change_3"] = out["news_z"].diff(3)
    out["buoy_change_1"] = out["buoy_phys_z"].diff(1)
    out["buoy_change_3"] = out["buoy_phys_z"].diff(3)
    out["news_accel"] = out["news_change_1"].diff(1)
    out["buoy_accel"] = out["buoy_change_1"].diff(1)
    out["news_buoy_gap"] = out["news_z"] - out["buoy_phys_z"]
    out["fresh_buoy"] = out["buoy_staleness_days"].between(0, 3) & np.isfinite(out["buoy_phys_z"])
    out["news_known"] = out["news_z"].notna()
    return out
