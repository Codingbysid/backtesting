"""Separately testable sleeve hypotheses. Each returns daily target weights."""

from __future__ import annotations

import pandas as pd

from src.ccfa_v2.features import build_features

TICKERS = ["FRO", "STNG", "USO"]
FLAT = {"FRO": 0.0, "STNG": 0.0, "USO": 0.0}
FADE = {"FRO": 0.50, "STNG": 0.0, "USO": -0.50}
FRICTION = {"FRO": 0.50, "STNG": 0.50, "USO": 0.0}
SHORT_TANKERS = {"FRO": -0.50, "STNG": -0.50, "USO": 0.0}


def _weights_from_flags(index: pd.Index, active: pd.Series, hold: int, book: dict[str, float]) -> pd.DataFrame:
    if hold < 1:
        raise ValueError("hold must be at least 1")
    left = 0
    rows = []
    flags = active.fillna(False).to_numpy()
    for flag in flags:
        if left > 0:
            left -= 1
            rows.append(book)
            continue
        if flag:
            left = hold - 1
            rows.append(book)
        else:
            rows.append(FLAT)
    return pd.DataFrame(rows, index=index, columns=TICKERS)


def _ready(features: pd.DataFrame) -> pd.Series:
    return features["fresh_buoy"].fillna(False) & features["news_known"].fillna(False)


def sleeve_a_fade(features: pd.DataFrame, hold: int = 1, percentile_col: str = "news_percentile_65") -> pd.DataFrame:
    """Loud news without a stressed physical book. Hold is 1 session by default."""
    gate = (
        _ready(features)
        & features["news_z"].ge(features[percentile_col])
        & features["buoy_phys_z"].lt(1.0)
    )
    return _weights_from_flags(features.index, gate, hold, FADE)


def sleeve_b_friction(features: pd.DataFrame, hold: int = 2) -> pd.DataFrame:
    gate = _ready(features) & features["buoy_phys_z"].ge(1.0) & features["news_z"].ge(0.5)
    return _weights_from_flags(features.index, gate, hold, FRICTION)


def sleeve_c_silent(features: pd.DataFrame, hold: int = 1) -> pd.DataFrame:
    gate = (
        _ready(features)
        & features["buoy_phys_z"].ge(1.5)
        & features["news_z"].lt(0.0)
        & features["buoy_change_1"].gt(0.0)
    )
    return _weights_from_flags(features.index, gate, hold, FRICTION)


def sleeve_d_normalization(features: pd.DataFrame, hold: int = 1) -> pd.DataFrame:
    """Short tankers after a hot buoy reading cools. Borrow cost is not in the price PnL."""
    previous = features["buoy_phys_z"].shift(1)
    gate = (
        _ready(features)
        & previous.ge(1.5)
        & features["buoy_change_1"].le(-0.75)
        & features["buoy_phys_z"].lt(previous)
    )
    return _weights_from_flags(features.index, gate, hold, SHORT_TANKERS)


def static_book(
    features: pd.DataFrame,
    hold: int,
    news_fade: float = 2.0,
    friction_news: float = 1.5,
    friction_buoy: float = 1.5,
) -> pd.DataFrame:
    """Paper-style gates. Friction wins when both gates are open. One sleeve at a time."""
    ready = _ready(features)
    friction = ready & features["buoy_phys_z"].ge(friction_buoy) & features["news_z"].ge(friction_news)
    fade = ready & features["news_z"].ge(news_fade) & ~friction
    left = 0
    book = FLAT
    rows = []
    for is_friction, is_fade in zip(friction.fillna(False), fade.fillna(False)):
        if left > 0:
            left -= 1
        elif is_friction:
            book = FRICTION
            left = hold - 1
        elif is_fade:
            book = FADE
            left = hold - 1
        else:
            book = FLAT
            left = 0
        rows.append(book)
    return pd.DataFrame(rows, index=features.index, columns=TICKERS)


def production_like_fade(features: pd.DataFrame, news_min: float, hold: int) -> pd.DataFrame:
    """Static news gate, no calm-physical filter. Matches the paper fade, not the research fade."""
    gate = _ready(features) & features["news_z"].ge(news_min)
    return _weights_from_flags(features.index, gate, hold, FADE)


SLEEVES = {
    "A_fade": sleeve_a_fade,
    "B_friction": sleeve_b_friction,
    "C_silent": sleeve_c_silent,
    "D_normalization": sleeve_d_normalization,
}


def sleeve_frame(scores: pd.DataFrame, name: str, **kwargs) -> tuple[pd.DataFrame, pd.DataFrame]:
    features = build_features(scores)
    weights = SLEEVES[name](features, **kwargs)
    return features, weights
