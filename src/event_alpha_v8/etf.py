"""Broader defensive ETF features and allocations."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha_v71.trend import week_end_mask

MOM = 126
VOL = 63

ETF_GROUPS = {
    "nominal_bonds": ["TLT", "IEF", "SHY"],
    "inflation_bonds": ["TIP"],
    "precious_metals": ["GLD", "SLV"],
    "commodities": ["DBC", "DBA"],
    "currency": ["UUP"],
    "international_equity": ["EFA", "EEM"],
    "real_estate": ["VNQ"],
}

BROAD_ETFS = [t for group in ETF_GROUPS.values() for t in group]
ORIGINAL_ETFS = ["TLT", "IEF", "GLD", "DBC", "UUP"]


def compute_features(closes: pd.DataFrame, tickers: list[str]) -> dict:
    px = closes[tickers].astype(float)
    rets = px.pct_change(fill_method=None)
    momentum = px.div(px.shift(MOM)).sub(1.0)
    volatility = rets.shift(1).rolling(VOL, min_periods=VOL).std(ddof=1)
    return {"momentum": momentum, "volatility": volatility}


def inverse_vol_weights(momentum: pd.Series, volatility: pd.Series) -> pd.Series:
    weights = pd.Series(0.0, index=momentum.index)
    eligible = momentum.gt(0) & volatility.gt(0) & np.isfinite(momentum) & np.isfinite(volatility)
    if not bool(eligible.any()):
        return weights
    inv = 1.0 / volatility[eligible]
    weights.loc[inv.index] = inv / inv.sum()
    return weights


def grouped_defensive_weights(momentum, volatility, groups=ETF_GROUPS):
    weights = pd.Series(0.0, index=momentum.index)
    eligible_groups = {}
    for group, tickers in groups.items():
        eligible = [
            ticker
            for ticker in tickers
            if ticker in momentum.index
            and ticker in volatility.index
            and np.isfinite(momentum[ticker])
            and np.isfinite(volatility[ticker])
            and momentum[ticker] > 0
            and volatility[ticker] > 0
        ]
        if eligible:
            eligible_groups[group] = eligible
    if not eligible_groups:
        return weights
    group_budget = 1.0 / len(eligible_groups)
    for tickers in eligible_groups.values():
        inverse = 1.0 / volatility.loc[tickers]
        local = inverse / inverse.sum()
        weights.loc[tickers] = group_budget * local
    if weights.sum() > 1.0 + 1e-10:
        raise ValueError("ETF leverage violation")
    return weights


def weekly_targets(closes: pd.DataFrame, tickers: list[str], method: str) -> pd.DataFrame:
    feats = compute_features(closes, tickers)
    rows = []
    for dt in closes.index:
        mom = feats["momentum"].loc[dt]
        vol = feats["volatility"].loc[dt]
        if method == "inverse_vol":
            w = inverse_vol_weights(mom, vol)
        elif method == "grouped":
            w = grouped_defensive_weights(mom, vol)
        else:
            raise ValueError(method)
        rows.append(w.reindex(tickers).fillna(0.0))
    weights = pd.DataFrame(rows, index=closes.index)
    mask = week_end_mask(closes.index)
    return weights.where(mask, np.nan).ffill().fillna(0.0)
