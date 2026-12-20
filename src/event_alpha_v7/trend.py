"""S5 defensive ETF trend. Weekly decisions, next-open execution, cash fallback."""

from __future__ import annotations

import numpy as np
import pandas as pd

ETFS = ("TLT", "IEF", "GLD", "DBC", "UUP")
MOM_LOOKBACK = 126
VOL_LOOKBACK = 63
ONE_WAY_COST = 0.0005  # 5 bps per side on liquid ETFs


def week_end_mask(calendar: pd.DatetimeIndex) -> pd.Series:
    weeks = pd.Series(calendar.to_period("W-SUN"), index=calendar)
    last = weeks.ne(weeks.shift(-1))
    last.iloc[-1] = True
    return last


def target_weights(close: pd.DataFrame, asof_loc: int) -> pd.Series:
    """Weights known at the close of asof_loc. Volatility uses returns through asof_loc-1."""
    weights = pd.Series(0.0, index=list(ETFS))
    if asof_loc < MOM_LOOKBACK or asof_loc < VOL_LOOKBACK + 1:
        return weights
    mom = close.iloc[asof_loc] / close.iloc[asof_loc - MOM_LOOKBACK] - 1.0
    rets = close.pct_change(fill_method=None)
    vol = rets.iloc[asof_loc - VOL_LOOKBACK : asof_loc].std(ddof=1)
    eligible = [t for t in ETFS if np.isfinite(mom[t]) and mom[t] > 0 and np.isfinite(vol[t]) and vol[t] > 0]
    if not eligible:
        return weights
    inv = pd.Series({t: 1.0 / float(vol[t]) for t in eligible})
    inv = inv / inv.sum()
    weights.loc[inv.index] = inv
    return weights


def simulate_trend(opens: pd.DataFrame, closes: pd.DataFrame, cost_multiplier: float = 1.0, delay_bars: int = 0) -> dict:
    calendar = opens.index
    n = len(calendar)
    decision = week_end_mask(calendar)
    pending = None
    pending_exec = None
    weights = pd.Series(0.0, index=list(ETFS))
    rows = []
    new_entries = 0
    rebalances = 0
    one_way = ONE_WAY_COST * cost_multiplier
    for i, dt in enumerate(calendar):
        cost = 0.0
        entered = 0
        if pending is not None and i == pending_exec:
            turnover = float((pending - weights).abs().sum())
            started = [t for t in ETFS if pending[t] > 1e-12 and weights[t] <= 1e-12]
            entered = len(started)
            new_entries += entered
            if turnover > 1e-12:
                rebalances += 1
            cost += turnover * one_way
            weights = pending
            pending = None
            pending_exec = None
        gross = 0.0
        if i < n - 1:
            for t in ETFS:
                o0 = float(opens.iloc[i][t])
                o1 = float(opens.iloc[i + 1][t])
                if weights[t] and np.isfinite(o0) and np.isfinite(o1) and o0 > 0 and o1 > 0:
                    gross += float(weights[t]) * (o1 / o0 - 1.0)
        # Decision at today's close, execution at the next open plus optional delay.
        if bool(decision.iloc[i]) and i < n - 1:
            pending = target_weights(closes[list(ETFS)], i)
            pending_exec = min(i + 1 + delay_bars, n - 1)
            if pending_exec <= i:
                pending = None
        rows.append(
            {
                "date": dt,
                "net_ret": gross - cost,
                "gross_ret": gross,
                "cost_ret": cost,
                "gross_exposure": float(weights.sum()),
                "new_entries": entered,
            }
        )
    daily = pd.DataFrame(rows).set_index("date")
    return {"daily": daily, "new_entries": new_entries, "rebalances": rebalances}
