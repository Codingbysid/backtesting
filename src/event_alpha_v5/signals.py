"""V5 signal generators with an injectable ticker-to-sector map."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha.config import SECTOR_TO_ETF, TICKER_TO_SECTOR
from src.event_alpha.signals import EventCandidate, generate_form4_cluster_events
from src.event_alpha_v4.signals_v4 import _collect_events


def _sector_map(ticker_to_sector: dict[str, str] | None) -> dict[str, str]:
    return ticker_to_sector if ticker_to_sector is not None else dict(TICKER_TO_SECTOR)


def generate_s1_insider_60d(
    form4_purchases: pd.DataFrame,
    eligible: pd.DataFrame,
    ticker_to_sector: dict[str, str] | None = None,
    hold_bars: int = 60,
    sleeve_name: str = "S1_form4_cluster_60d",
) -> list[EventCandidate]:
    events = generate_form4_cluster_events(
        form4_purchases,
        eligible,
        min_insiders=2,
        cluster_window_days=10,
        min_cluster_usd=100_000.0,
        hold_bars=hold_bars,
        sleeve_name=sleeve_name,
    )
    mapping = _sector_map(ticker_to_sector)
    remapped: list[EventCandidate] = []
    for ev in events:
        remapped.append(
            EventCandidate(
                sleeve=ev.sleeve,
                ticker=ev.ticker,
                sector=mapping.get(ev.ticker, ev.sector),
                signal_date=ev.signal_date,
                hold_bars=ev.hold_bars,
                score=ev.score,
                reason=ev.reason,
            )
        )
    return remapped


def _causal_gap_matrices(
    panels: dict[str, pd.DataFrame],
    ticker_to_sector: dict[str, str],
) -> dict[str, pd.DataFrame]:
    elig = panels["eligible"]
    eq_cols = list(elig.columns)
    op = panels["open"][eq_cols]
    cl = panels["close"][eq_cols]
    vo = panels["volume"][eq_cols]
    cl_all = panels["close"]
    dv = cl * vo
    dv_lag = dv.shift(1)
    dv_z_20 = (dv - dv_lag.rolling(20, min_periods=15).mean()) / dv_lag.rolling(20, min_periods=15).std().replace(0.0, np.nan)
    ret_1d = cl.pct_change(1, fill_method=None)
    ret_3d = cl.pct_change(3, fill_method=None)
    gap_1d = op / cl.shift(1) - 1.0
    sma_50 = cl.shift(1).rolling(50, min_periods=40).mean()
    sma_200 = cl.shift(1).rolling(200, min_periods=150).mean()
    mom_126_21 = cl.shift(21).pct_change(126, fill_method=None)
    mom_rank = mom_126_21.where(elig.astype(bool)).rank(axis=1, pct=True)
    etf_ret = {}
    for tk in eq_cols:
        etf = SECTOR_TO_ETF.get(ticker_to_sector.get(tk, ""), "")
        if etf and etf in cl_all.columns:
            etf_ret[tk] = cl_all[etf].pct_change(1, fill_method=None)
        else:
            etf_ret[tk] = pd.Series(np.nan, index=cl.index)
    rel_sector = ret_1d - pd.DataFrame(etf_ret, index=cl.index)
    return {
        "op": op,
        "cl": cl,
        "dv_z_20": dv_z_20,
        "ret_1d": ret_1d,
        "ret_3d": ret_3d,
        "gap_1d": gap_1d,
        "sma_50": sma_50,
        "sma_200": sma_200,
        "mom_rank": mom_rank,
        "rel_sector": rel_sector,
    }


def generate_s2_pead_gap_events(
    panels: dict[str, pd.DataFrame],
    ticker_to_sector: dict[str, str] | None = None,
    gap_thresh: float = 0.03,
    vol_z_thresh: float = 2.5,
    rel_sector_thresh: float = 0.02,
    hold_bars: int = 20,
    sleeve_name: str = "S2_pead_gap_20d",
) -> list[EventCandidate]:
    mapping = _sector_map(ticker_to_sector)
    elig = panels["eligible"].astype(bool)
    mats = _causal_gap_matrices(panels, mapping)
    trigger = (
        elig
        & mats["gap_1d"].ge(gap_thresh)
        & mats["dv_z_20"].ge(vol_z_thresh)
        & mats["cl"].ge(mats["op"])
        & mats["rel_sector"].ge(rel_sector_thresh)
        & mats["cl"].gt(mats["sma_50"])
    ).fillna(False)
    score_df = mats["dv_z_20"] + 20.0 * mats["gap_1d"]
    gap_np = mats["gap_1d"].to_numpy(dtype=float)
    dv_np = mats["dv_z_20"].to_numpy(dtype=float)
    rel_np = mats["rel_sector"].to_numpy(dtype=float)
    col_map = {c: j for j, c in enumerate(trigger.columns)}

    def _reason(tk: str, p: int) -> str:
        j = col_map[tk]
        return f"gap={gap_np[p, j]*100:.1f}%,dv_z20={dv_np[p, j]:.2f},rel_sec={rel_np[p, j]*100:.1f}%"

    events = _collect_events(trigger, score_df, _reason, hold_bars, sleeve_name)
    return [
        EventCandidate(ev.sleeve, ev.ticker, mapping.get(ev.ticker, "Unknown"), ev.signal_date, ev.hold_bars, ev.score, ev.reason)
        for ev in events
    ]


def generate_s4_mom_pullback_events(
    panels: dict[str, pd.DataFrame],
    ticker_to_sector: dict[str, str] | None = None,
    mom_pct_thresh: float = 0.75,
    ret3_thresh: float = -0.05,
    max_dv_z20: float = 1.5,
    hold_bars: int = 20,
    sleeve_name: str = "S4_mom_pullback_20d",
) -> list[EventCandidate]:
    mapping = _sector_map(ticker_to_sector)
    elig = panels["eligible"].astype(bool)
    mats = _causal_gap_matrices(panels, mapping)
    trigger = (
        elig
        & mats["mom_rank"].ge(mom_pct_thresh)
        & mats["cl"].gt(mats["sma_200"])
        & mats["ret_3d"].le(ret3_thresh)
        & mats["dv_z_20"].notna()
        & mats["dv_z_20"].le(max_dv_z20)
    ).fillna(False)
    score_df = mats["mom_rank"] - 5.0 * mats["ret_3d"]
    mr_np = mats["mom_rank"].to_numpy(dtype=float)
    r3_np = mats["ret_3d"].to_numpy(dtype=float)
    dv_np = mats["dv_z_20"].to_numpy(dtype=float)
    col_map = {c: j for j, c in enumerate(trigger.columns)}

    def _reason(tk: str, p: int) -> str:
        j = col_map[tk]
        return f"mom_pct={mr_np[p, j]:.2f},ret3={r3_np[p, j]*100:.1f}%,dv_z20={dv_np[p, j]:.2f}"

    events = _collect_events(trigger, score_df, _reason, hold_bars, sleeve_name)
    return [
        EventCandidate(ev.sleeve, ev.ticker, mapping.get(ev.ticker, "Unknown"), ev.signal_date, ev.hold_bars, ev.score, ev.reason)
        for ev in events
    ]


def generate_s2_earnings_events(
    panels: dict[str, pd.DataFrame],
    earnings: pd.DataFrame,
    ticker_to_sector: dict[str, str] | None = None,
    min_reaction: float = 0.02,
    hold_bars: int = 20,
    sleeve_name: str = "S2_earn_20d",
) -> list[EventCandidate]:
    """Long names whose first known 8-K 2.02 session closes at least +2%."""
    mapping = _sector_map(ticker_to_sector)
    if earnings is None or earnings.empty:
        return []
    elig = panels["eligible"].astype(bool)
    cl = panels["close"]
    ret_1d = cl.pct_change(1, fill_method=None)
    cal = list(elig.index)
    date_to_pos = {pd.Timestamp(d).normalize(): i for i, d in enumerate(cal)}
    work = earnings.copy()
    work["signal_date"] = pd.to_datetime(work["signal_date"]).dt.tz_localize(None).dt.normalize()
    work = work[work["ticker"].isin(elig.columns)]
    events: list[EventCandidate] = []
    last_pos: dict[str, int] = {}
    work = work.sort_values(["ticker", "signal_date", "ACCESSION_NUMBER"])
    for rec in work.itertuples(index=False):
        ticker = str(rec.ticker)
        sd = pd.Timestamp(rec.signal_date).normalize()
        p = date_to_pos.get(sd)
        if p is None:
            continue
        if p - last_pos.get(ticker, -10_000) < hold_bars:
            continue
        if ticker not in elig.columns or not bool(elig.iloc[p][ticker]):
            continue
        reaction = float(ret_1d.iloc[p][ticker]) if ticker in ret_1d.columns else np.nan
        if not np.isfinite(reaction) or reaction < min_reaction:
            continue
        events.append(
            EventCandidate(
                sleeve=sleeve_name,
                ticker=ticker,
                sector=mapping.get(ticker, "Unknown"),
                signal_date=cal[p],
                hold_bars=hold_bars,
                score=float(reaction),
                reason=f"earn_react={reaction*100:.1f}%",
            )
        )
        last_pos[ticker] = p
    return sorted(events, key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve))
