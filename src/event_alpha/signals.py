"""Causal event generators for the 3 independent Event Alpha families (zero ML, zero lookahead)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from src.event_alpha.config import EQUITY_UNIVERSE, SECTOR_TO_ETF, TICKER_TO_SECTOR


@dataclass(frozen=True)
class EventCandidate:
    sleeve: str
    ticker: str
    sector: str
    signal_date: pd.Timestamp
    hold_bars: int
    score: float
    reason: str


def generate_form4_cluster_events(
    form4_purchases: pd.DataFrame,
    eligible: pd.DataFrame,
    min_insiders: int = 2,
    cluster_window_days: int = 10,
    min_cluster_usd: float = 100_000.0,
    hold_bars: int = 20,
    sleeve_name: str = "S1_form4_cluster",
) -> list[EventCandidate]:
    """
    Detect causal SEC Form 4 insider open-market purchase clusters:
    >= `min_insiders` distinct RPTOWNERCIKs within `cluster_window_days` trading days,
    with cluster aggregate dollar purchase >= `min_cluster_usd`, subject to lagged liquidity eligibility.
    Applies `hold_bars` cooldown per ticker so one cluster triggers one economic trade lot.
    """
    if form4_purchases.empty:
        return []

    cal = pd.DatetimeIndex(eligible.index).sort_values().unique()
    date_to_pos = {d: i for i, d in enumerate(cal)}

    work = form4_purchases.copy()
    work["signal_date"] = pd.to_datetime(work["signal_date"]).dt.tz_localize(None).dt.normalize()
    work = work[work["ticker"].isin(eligible.columns) & work["signal_date"].isin(date_to_pos)].copy()
    if work.empty:
        return []

    work["pos"] = work["signal_date"].map(date_to_pos)
    events: list[EventCandidate] = []

    for ticker, grp in work.groupby("ticker"):
        grp = grp.sort_values("pos")
        # Group by signal day first; then inspect rolling `cluster_window_days` lookback
        unique_days = sorted(grp["pos"].unique())
        last_fired_pos = -10_000
        for p in unique_days:
            if p - last_fired_pos < hold_bars:
                continue
            dt = cal[p]
            if not bool(eligible.loc[dt, ticker]):
                continue
            win = grp[(grp["pos"] > p - cluster_window_days) & (grp["pos"] <= p)]
            n_ins = int(win["RPTOWNERCIK"].nunique())
            tot_usd = float(win["dollar_value"].sum())
            if n_ins >= min_insiders and tot_usd >= min_cluster_usd:
                score = float(n_ins) + np.log10(max(tot_usd, 1.0)) / 10.0
                events.append(
                    EventCandidate(
                        sleeve=sleeve_name,
                        ticker=str(ticker),
                        sector=TICKER_TO_SECTOR.get(str(ticker), "Unknown"),
                        signal_date=dt,
                        hold_bars=hold_bars,
                        score=score,
                        reason=f"insiders={n_ins},usd=${tot_usd:,.0f}",
                    )
                )
                last_fired_pos = p

    return sorted(events, key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve))


def generate_abnormal_volume_events(
    panels: dict[str, pd.DataFrame],
    vol_z_thresh: float = 2.5,
    min_ret_1d: float = 0.02,
    hold_bars: int = 10,
    sleeve_name: str = "S2_abn_vol_cont",
) -> list[EventCandidate]:
    """
    Causal abnormal dollar-volume continuation breakout:
    - Lagged 20d dollar-volume z-score >= `vol_z_thresh` (strictly shifted stats <= t-1)
    - Daily return >= `min_ret_1d` and close in upper 30% of intraday high-low range
    - Close > lagged 50d SMA and lagged liquidity eligible
    """
    elig = panels["eligible"]
    eq_cols = list(elig.columns)
    c = panels["close"][eq_cols]
    h = panels["high"][eq_cols]
    l = panels["low"][eq_cols]
    v = panels["volume"][eq_cols]

    dv = c * v
    dv_mean = dv.shift(1).rolling(20, min_periods=15).mean()
    dv_std = dv.shift(1).rolling(20, min_periods=15).std().replace(0.0, np.nan)
    dv_z = (dv - dv_mean) / dv_std

    ret_1d = c.pct_change(1, fill_method=None)
    hl_span = (h - l).replace(0.0, np.nan)
    close_loc = (c - l) / hl_span
    sma_50 = c.shift(1).rolling(50, min_periods=40).mean()

    trigger = (
        elig
        & dv_z.ge(vol_z_thresh)
        & ret_1d.ge(min_ret_1d)
        & close_loc.ge(0.70)
        & c.gt(sma_50)
    ).fillna(False)

    cal = list(elig.index)
    events: list[EventCandidate] = []
    for ticker in eq_cols:
        col_mask = trigger[ticker].to_numpy()
        z_arr = dv_z[ticker].to_numpy()
        r_arr = ret_1d[ticker].to_numpy()
        last_pos = -10_000
        for p, fired in enumerate(col_mask):
            if not fired or (p - last_pos < hold_bars):
                continue
            events.append(
                EventCandidate(
                    sleeve=sleeve_name,
                    ticker=ticker,
                    sector=TICKER_TO_SECTOR.get(ticker, "Unknown"),
                    signal_date=cal[p],
                    hold_bars=hold_bars,
                    score=float(z_arr[p]),
                    reason=f"dv_z={z_arr[p]:.2f},ret1d={r_arr[p]*100:.1f}%",
                )
            )
            last_pos = p

    return sorted(events, key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve))


def generate_industry_dislocation_events(
    panels: dict[str, pd.DataFrame],
    z_thresh: float = 2.0,
    lookback: int = 5,
    hold_bars: int = 5,
    sleeve_name: str = "S3_ind_dislocation",
) -> list[EventCandidate]:
    """
    Causal industry-relative price dislocation (short-term oversold leader vs GICS sector ETF):
    - Stock 5d return minus GICS sector ETF 5d return <= -`z_thresh` * lagged 60d std
    - Uptrend filter (`close > lagged 60d SMA`) and lagged liquidity eligible
    """
    elig = panels["eligible"]
    eq_cols = list(elig.columns)
    c_all = panels["close"]
    cal = list(elig.index)
    events: list[EventCandidate] = []

    for ticker in eq_cols:
        sector = TICKER_TO_SECTOR.get(ticker)
        etf = SECTOR_TO_ETF.get(sector or "")
        if not etf or etf not in c_all.columns:
            continue
        cs = c_all[ticker]
        ce = c_all[etf]
        ex_ret = cs.pct_change(lookback, fill_method=None) - ce.pct_change(lookback, fill_method=None)
        ex_mu = ex_ret.shift(1).rolling(60, min_periods=40).mean()
        ex_sd = ex_ret.shift(1).rolling(60, min_periods=40).std().replace(0.0, np.nan)
        ex_z = (ex_ret - ex_mu) / ex_sd
        sma_60 = cs.shift(1).rolling(60, min_periods=40).mean()

        trig = (elig[ticker] & ex_z.le(-abs(z_thresh)) & cs.gt(sma_60)).fillna(False).to_numpy()
        z_arr = ex_z.to_numpy()
        last_pos = -10_000
        for p, fired in enumerate(trig):
            if not fired or (p - last_pos < hold_bars):
                continue
            events.append(
                EventCandidate(
                    sleeve=sleeve_name,
                    ticker=ticker,
                    sector=sector or "Unknown",
                    signal_date=cal[p],
                    hold_bars=hold_bars,
                    score=float(-z_arr[p]),
                    reason=f"rel_etf={etf},ex_z={z_arr[p]:.2f}",
                )
            )
            last_pos = p

    return sorted(events, key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve))
