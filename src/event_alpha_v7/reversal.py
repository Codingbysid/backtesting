"""S6 sector-neutral residual reversal. Distinct from the rejected S3 rule."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha.config import SECTOR_TO_ETF, TICKER_TO_SECTOR, EventAlphaConfig
from src.event_alpha.signals import EventCandidate

BETA_LOOKBACK = 126
RESID_LOOKBACK = 5
VOL_LOOKBACK = 63
Z_ENTRY = -2.0
HOLD = 5
ETF_ONE_WAY = 0.0005
ETF_BORROW = 0.0050


def residual_returns(panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = panels["close"]
    rets = close.pct_change(fill_method=None)
    spy = rets["SPY"]
    out = {}
    for ticker in panels["eligible"].columns:
        sector = TICKER_TO_SECTOR.get(ticker)
        etf = SECTOR_TO_ETF.get(sector or "")
        if ticker not in rets.columns or not etf or etf not in rets.columns:
            continue
        y = rets[ticker]
        x1 = spy
        x2 = rets[etf]
        # Exposure on day t uses the prior 126 sessions only.
        cov = pd.concat([y, x1, x2], axis=1)
        resid = pd.Series(np.nan, index=rets.index)
        values = cov.to_numpy(dtype=float)
        for i in range(BETA_LOOKBACK, len(cov)):
            window = values[i - BETA_LOOKBACK : i]
            if np.isnan(window).any():
                continue
            yy = window[:, 0]
            xx = np.column_stack([np.ones(BETA_LOOKBACK), window[:, 1], window[:, 2]])
            try:
                beta = np.linalg.lstsq(xx, yy, rcond=None)[0]
            except np.linalg.LinAlgError:
                continue
            row = values[i]
            if np.isnan(row).any():
                continue
            resid.iloc[i] = row[0] - (beta[0] + beta[1] * row[1] + beta[2] * row[2])
        out[ticker] = resid
    return pd.DataFrame(out)


def event_window_mask(calendar, events, before: int = 5, after: int = 5) -> dict[str, set]:
    blocked: dict[str, set] = {}
    pos = {pd.Timestamp(d): i for i, d in enumerate(calendar)}
    for event in events:
        day = pd.Timestamp(event.signal_date).normalize()
        if day not in pos:
            continue
        i = pos[day]
        lo = max(0, i - before)
        hi = min(len(calendar) - 1, i + after)
        blocked.setdefault(event.ticker, set()).update(range(lo, hi + 1))
    return blocked


def generate_reversal_events(panels, blocked_events) -> list[EventCandidate]:
    resid = residual_returns(panels)
    calendar = panels["eligible"].index
    blocked = event_window_mask(calendar, blocked_events)
    events = []
    for ticker in resid.columns:
        series = resid[ticker]
        vol = series.shift(1).rolling(VOL_LOOKBACK, min_periods=40).std()
        window = series.rolling(RESID_LOOKBACK, min_periods=RESID_LOOKBACK).sum()
        z = window / (vol * np.sqrt(RESID_LOOKBACK))
        last = -10_000
        sector = TICKER_TO_SECTOR.get(ticker, "Unknown")
        for i, day in enumerate(calendar):
            if i - last < HOLD:
                continue
            if not bool(panels["eligible"].iloc[i][ticker]):
                continue
            if i in blocked.get(ticker, set()):
                continue
            score = z.iloc[i]
            if not np.isfinite(score) or score > Z_ENTRY:
                continue
            events.append(
                EventCandidate(
                    sleeve="S6_resid_reversal_5d",
                    ticker=ticker,
                    sector=sector,
                    signal_date=day,
                    hold_bars=HOLD,
                    score=float(-score),
                    reason=f"resid_z={score:.2f}",
                )
            )
            last = i
    return sorted(events, key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve))


def replay_hedged(events, panels, cfg: EventAlphaConfig, cost_multiplier: float = 1.0, delay_bars: int = 0) -> dict:
    """Long the residual loser at half size and short the matching sector ETF.

    Long gross is capped at 50% and the matching short keeps total gross at or below 100%.
    The hedged path is then scaled to the 8% volatility target with no leverage above 1.
    """
    from dataclasses import replace

    from scripts.event_alpha.run_v5_alpha import _replay_long
    from src.event_alpha_v7.allocate import _vol_scale

    half = replace(cfg, max_position_weight=0.05, max_sector_exposure=0.15, max_gross_exposure=0.50)
    long_book = _replay_long(events, panels, half, vol_target=None, cost_multiplier=cost_multiplier, delay_bars=delay_bars)
    daily = long_book["replay"]["daily"].copy()
    opens = panels["open"]
    trades = long_book["sim"]["trades"].copy()
    hedge_ret = pd.Series(0.0, index=daily.index)
    hedge_cost = pd.Series(0.0, index=daily.index)
    if not trades.empty:
        trades["entry_date"] = pd.to_datetime(trades["entry_date"])
        trades["exit_date"] = pd.to_datetime(trades["exit_date"])
        cal = list(opens.index)
        pos = {pd.Timestamp(d): i for i, d in enumerate(cal)}
        active = []
        by_entry: dict[int, list] = {}
        for row in trades.itertuples(index=False):
            by_entry.setdefault(pos[pd.Timestamp(row.entry_date)], []).append(row)
        for i, dt in enumerate(cal):
            still = []
            for lot in active:
                if i >= lot["exit"] or i == len(cal) - 1:
                    hedge_cost.iloc[i] += lot["w"] * ETF_ONE_WAY * cost_multiplier
                else:
                    still.append(lot)
            active = still
            for row in by_entry.get(i, []):
                active.append(
                    {
                        "etf": SECTOR_TO_ETF[str(row.sector)],
                        "w": float(row.weight),
                        "exit": pos[pd.Timestamp(row.exit_date)],
                    }
                )
                hedge_cost.iloc[i] += float(row.weight) * ETF_ONE_WAY * cost_multiplier
            if i < len(cal) - 1:
                for lot in active:
                    o0 = float(opens.iloc[i][lot["etf"]])
                    o1 = float(opens.iloc[i + 1][lot["etf"]])
                    if np.isfinite(o0) and np.isfinite(o1) and o0 > 0 and o1 > 0:
                        hedge_ret.iloc[i] -= lot["w"] * (o1 / o0 - 1.0)
                    hedge_cost.iloc[i] += lot["w"] * ETF_BORROW / 252.0
    raw = daily["net_ret"] + hedge_ret - hedge_cost
    daily["hedge_ret"] = hedge_ret
    daily["hedge_cost"] = hedge_cost
    daily["net_ret"] = _vol_scale(raw, 0.08, 63)
    daily["gross_exposure"] = daily["long_exposure"] * 2.0
    return {"daily": daily, "sim": long_book["sim"], "plans": long_book["plans"], "long": long_book}
