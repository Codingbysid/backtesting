"""Share-accounted defensive sleeve returns and the constant-weight diagnostic."""

from __future__ import annotations

import pandas as pd

from src.event_alpha_v71.trend import simulate_share_account


def share_account_sleeve_returns(opens, closes, calendar, cost_multiplier=1.0, delay_bars=0) -> pd.Series:
    result = simulate_share_account(
        opens,
        closes,
        calendar,
        cost_multiplier=cost_multiplier,
        delay_bars=delay_bars,
        liquidate=True,
    )
    return result["daily"]["net_ret"].astype(float)


def constant_weight_sleeve_returns(opens, targets, cost_bps=5.0) -> pd.Series:
    """Diagnostic only. Holds the decision weight fixed between weekly decisions."""
    tickers = list(targets.columns)
    rets = []
    prev = pd.Series(0.0, index=tickers)
    for i, dt in enumerate(targets.index):
        weight = targets.loc[dt]
        cost = float((weight - prev).abs().sum()) * cost_bps / 10_000.0
        gross = 0.0
        if i < len(targets) - 1:
            start = opens.loc[dt, tickers]
            end = opens.loc[targets.index[i + 1], tickers]
            gross = float((weight * (end / start - 1.0)).sum())
        rets.append(gross - cost)
        prev = weight
    return pd.Series(rets, index=targets.index)
