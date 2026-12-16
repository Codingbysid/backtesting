"""Next-open execution. Decision on close t earns the move from open t+1 to open t+2."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.ccfa_v2.config import COST_BPS, TICKERS


def evaluate_strategy(
    weights: pd.DataFrame,
    opens: pd.DataFrame,
    cost_multiplier: float = 1.0,
    cost_bps: dict[str, float] | None = None,
) -> pd.DataFrame:
    cols = list(TICKERS)
    bps = pd.Series(cost_bps or COST_BPS)
    weights = weights.loc[:, cols].astype(float)
    opens = opens.loc[:, cols].astype(float)
    if not weights.index.equals(opens.index):
        raise ValueError("Trading calendars must match")
    if not weights.index.is_unique or not weights.index.is_monotonic_increasing:
        raise ValueError("Expected ordered unique sessions")
    if not np.isfinite(weights.to_numpy()).all():
        raise ValueError("Invalid weights")
    if not np.isfinite(opens.to_numpy()).all() or (opens <= 0).any().any():
        raise ValueError("Invalid open prices")
    if (weights.abs().sum(axis=1) > 1.000001).any():
        raise ValueError("Gross exposure exceeded")
    if weights.abs().max().max() > 0.500001:
        raise ValueError("Ticker exposure exceeded")
    if len(opens) < 3:
        raise ValueError("Insufficient trading sessions")

    forward = opens.shift(-2).div(opens.shift(-1)).sub(1.0)
    held = weights.iloc[:-2].copy()
    rets = forward.iloc[:-2]
    previous = held.shift(1, fill_value=0.0)
    trades = held - previous
    costs = trades.abs().mul(bps / 10_000.0).sum(axis=1) * cost_multiplier
    turnover = trades.abs().sum(axis=1)
    # Close whatever is still on at the last settled session.
    costs.iloc[-1] += held.iloc[-1].abs().mul(bps / 10_000.0).sum() * cost_multiplier
    turnover.iloc[-1] += held.iloc[-1].abs().sum()
    gross = (held * rets).sum(axis=1)
    net = gross - costs
    equity = (1.0 + net).cumprod()
    peak = equity.cummax().clip(lower=1.0)
    exposure = held.abs().sum(axis=1)
    entries = (exposure > 0) & (exposure.shift(1, fill_value=0.0) == 0)
    return pd.DataFrame(
        {
            "gross_return": gross,
            "cost": costs,
            "net_return": net,
            "turnover": turnover,
            "exposure": exposure,
            "entry_from_flat": entries.astype(int),
            "equity": equity,
            "drawdown": equity / peak - 1.0,
        }
    )
