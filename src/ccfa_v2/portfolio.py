"""Net sleeve weights first, then cap gross and single-name exposure."""

from __future__ import annotations

import pandas as pd

from src.ccfa_v2.config import MAX_GROSS, MAX_NAME, TICKERS


def combine_sleeves(frames: list[pd.DataFrame]) -> pd.DataFrame:
    if not frames:
        raise ValueError("no sleeves to combine")
    total = frames[0].loc[:, list(TICKERS)].fillna(0.0).copy()
    for frame in frames[1:]:
        total = total.add(frame.loc[:, list(TICKERS)].fillna(0.0), fill_value=0.0)
    total = total.clip(lower=-MAX_NAME, upper=MAX_NAME)
    gross = total.abs().sum(axis=1)
    scale = gross.where(gross > MAX_GROSS, MAX_GROSS) / MAX_GROSS
    # scale is 1 when gross <= 1, and gross/1 when gross > 1, so divide by scale
    scale = scale.where(gross > MAX_GROSS, 1.0)
    return total.div(scale, axis=0).fillna(0.0)
