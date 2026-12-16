"""Adaptive fade challenger. The threshold is the prior 126 sessions, never today."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.ccfa_v2.features import causal_quantile


def shadow_targets(
    scores: pd.DataFrame,
    q: float = 0.60,
    hold: int = 1,
) -> pd.DataFrame:
    if hold not in (1, 2) or not 0 < q < 1:
        raise ValueError("Invalid gate or hold")
    if not scores.index.is_unique or not scores.index.is_monotonic_increasing:
        raise ValueError("Expected ordered trading sessions")

    news = scores["news_z"].where(scores["news_ok"].eq(True).fillna(False))
    news = news.replace([np.inf, -np.inf], np.nan)
    buoy = scores["buoy_phys_z"]
    fresh = scores["buoy_staleness_days"].between(0, 3)
    valid = (fresh & np.isfinite(buoy) & news.notna()).fillna(False)
    cut = causal_quantile(news, q)
    fade = (valid & (news >= cut) & (buoy < 1.5)).fillna(False)
    friction = (valid & (buoy >= 1.5) & (news >= 1.5)).fillna(False)

    state = "flat"
    left = 0
    weights = {
        "flat": (0.0, 0.0, 0.0),
        "fade": (0.5, 0.0, -0.5),
        "friction": (0.5, 0.5, 0.0),
    }
    rows = []
    for i in range(len(scores)):
        if left:
            left -= 1
        else:
            state = "friction" if friction.iloc[i] else "fade" if fade.iloc[i] else "flat"
            left = hold - 1 if state != "flat" else 0
        rows.append(weights[state])
    return pd.DataFrame(rows, index=scores.index, columns=["FRO", "STNG", "USO"])
