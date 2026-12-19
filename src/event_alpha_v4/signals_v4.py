"""Strictly causal Event Alpha V4 signal generators and event feature extractor.

Every generator and feature uses only observations available on or before signal_date t.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha.config import SECTOR_TO_ETF, TICKER_TO_SECTOR
from src.event_alpha.signals import EventCandidate, generate_form4_cluster_events

FEATURE_COLUMNS: tuple[str, ...] = (
    "dv_z_20",
    "dv_z_60",
    "gap_1d",
    "close_loc",
    "rel_sector_ret_1d",
    "mom_126_21_rank",
    "ret_3d",
    "dist_200d_sma",
    "lag_vol_20",
    "spy_vol_20",
    "spy_trend_200",
    "is_s1",
    "is_s4",
)


def _compute_causal_matrices(panels: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame | pd.Series]:
    """Precompute strictly causal daily feature matrices from OHLCV panels."""
    elig = panels["eligible"]
    eq_cols = list(elig.columns)
    op = panels["open"][eq_cols]
    cl = panels["close"][eq_cols]
    hi = panels["high"][eq_cols]
    lo = panels["low"][eq_cols]
    vo = panels["volume"][eq_cols]
    cl_all = panels["close"]

    dv = cl * vo
    dv_lag = dv.shift(1)
    dv_z_20 = (dv - dv_lag.rolling(20, min_periods=15).mean()) / dv_lag.rolling(20, min_periods=15).std().replace(0.0, np.nan)
    dv_z_60 = (dv - dv_lag.rolling(60, min_periods=40).mean()) / dv_lag.rolling(60, min_periods=40).std().replace(0.0, np.nan)

    ret_1d = cl.pct_change(1, fill_method=None)
    ret_3d = cl.pct_change(3, fill_method=None)
    gap_1d = op / cl.shift(1) - 1.0

    hl_span = (hi - lo).replace(0.0, np.nan)
    close_loc = (cl - lo) / hl_span

    sma_50 = cl.shift(1).rolling(50, min_periods=40).mean()
    sma_200 = cl.shift(1).rolling(200, min_periods=150).mean()
    dist_200d_sma = cl / sma_200 - 1.0

    # 6-month-skip-1-month momentum ranked cross-sectionally across eligible equities on each date
    mom_126_21 = cl.shift(21).pct_change(126, fill_method=None)
    mom_126_21_elig = mom_126_21.where(elig.astype(bool))
    mom_126_21_rank = mom_126_21_elig.rank(axis=1, pct=True)

    # Sector ETF 1-day relative return (aligned per stock)
    etf_ret_dict: dict[str, pd.Series] = {}
    for tk in eq_cols:
        sec = TICKER_TO_SECTOR.get(tk, "")
        etf = SECTOR_TO_ETF.get(sec, "")
        if etf and etf in cl_all.columns:
            etf_ret_dict[tk] = cl_all[etf].pct_change(1, fill_method=None)
        else:
            etf_ret_dict[tk] = pd.Series(np.nan, index=cl.index)
    etf_ret_1d = pd.DataFrame(etf_ret_dict, index=cl.index)
    rel_sector_ret_1d = ret_1d - etf_ret_1d

    # Lagged 20d annualized close-return volatility (strictly through t-1)
    lag_vol_20 = ret_1d.shift(1).rolling(20, min_periods=10).std() * np.sqrt(252.0)

    if "SPY" in cl_all.columns:
        spy_cl = cl_all["SPY"]
        spy_ret_1d = spy_cl.pct_change(1, fill_method=None)
        spy_vol_20 = spy_ret_1d.shift(1).rolling(20, min_periods=10).std() * np.sqrt(252.0)
        spy_sma_200 = spy_cl.shift(1).rolling(200, min_periods=150).mean()
        spy_trend_200 = spy_cl / spy_sma_200 - 1.0
    else:
        spy_vol_20 = pd.Series(np.nan, index=cl.index)
        spy_trend_200 = pd.Series(np.nan, index=cl.index)

    return {
        "op": op,
        "cl": cl,
        "dv_z_20": dv_z_20,
        "dv_z_60": dv_z_60,
        "ret_1d": ret_1d,
        "ret_3d": ret_3d,
        "gap_1d": gap_1d,
        "close_loc": close_loc,
        "sma_50": sma_50,
        "sma_200": sma_200,
        "dist_200d_sma": dist_200d_sma,
        "mom_126_21_rank": mom_126_21_rank,
        "rel_sector_ret_1d": rel_sector_ret_1d,
        "lag_vol_20": lag_vol_20,
        "spy_vol_20": spy_vol_20,
        "spy_trend_200": spy_trend_200,
    }


def _collect_events(
    trigger: pd.DataFrame,
    score_df: pd.DataFrame,
    reason_fn,
    hold_bars: int,
    sleeve_name: str,
) -> list[EventCandidate]:
    cal = list(trigger.index)
    events: list[EventCandidate] = []
    for ticker in trigger.columns:
        col_mask = trigger[ticker].fillna(False).to_numpy(dtype=bool)
        col_score = score_df[ticker].to_numpy(dtype=float)
        last_pos = -10_000
        for p, fired in enumerate(col_mask):
            if not fired or (p - last_pos < hold_bars):
                continue
            sc = float(col_score[p]) if np.isfinite(col_score[p]) else 0.0
            events.append(
                EventCandidate(
                    sleeve=sleeve_name,
                    ticker=str(ticker),
                    sector=TICKER_TO_SECTOR.get(str(ticker), "Unknown"),
                    signal_date=cal[p],
                    hold_bars=hold_bars,
                    score=sc,
                    reason=reason_fn(ticker, p),
                )
            )
            last_pos = p
    return sorted(events, key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve))


def generate_s1_insider_60d(
    form4_purchases: pd.DataFrame,
    eligible: pd.DataFrame,
    hold_bars: int = 60,
    sleeve_name: str = "S1_form4_cluster_60d",
) -> list[EventCandidate]:
    """Form 4 insider open-market purchase cluster held for 60 trading days."""
    return generate_form4_cluster_events(
        form4_purchases,
        eligible,
        min_insiders=2,
        cluster_window_days=10,
        min_cluster_usd=100_000.0,
        hold_bars=hold_bars,
        sleeve_name=sleeve_name,
    )


def generate_s2_pead_gap_events(
    panels: dict[str, pd.DataFrame],
    gap_thresh: float = 0.03,
    vol_z_thresh: float = 2.5,
    rel_sector_thresh: float = 0.02,
    hold_bars: int = 20,
    sleeve_name: str = "S2_pead_gap_20d",
) -> list[EventCandidate]:
    """Causal PEAD gap-and-go proxy with volume surge, accumulation, and sector confirmation."""
    elig = panels["eligible"].astype(bool)
    mats = _compute_causal_matrices(panels)
    op = mats["op"]
    cl = mats["cl"]
    gap = mats["gap_1d"]
    dv_z20 = mats["dv_z_20"]
    rel_sec = mats["rel_sector_ret_1d"]
    sma_50 = mats["sma_50"]

    trigger = (
        elig
        & gap.ge(gap_thresh)
        & dv_z20.ge(vol_z_thresh)
        & cl.ge(op)
        & rel_sec.ge(rel_sector_thresh)
        & cl.gt(sma_50)
    ).fillna(False)

    score_df = dv_z20 + 20.0 * gap
    gap_np = gap.to_numpy(dtype=float)
    dv_np = dv_z20.to_numpy(dtype=float)
    rel_np = rel_sec.to_numpy(dtype=float)
    col_map = {c: j for j, c in enumerate(trigger.columns)}

    def _reason(tk: str, p: int) -> str:
        j = col_map[tk]
        return f"gap={gap_np[p, j]*100:.1f}%,dv_z20={dv_np[p, j]:.2f},rel_sec={rel_np[p, j]*100:.1f}%"

    return _collect_events(trigger, score_df, _reason, hold_bars, sleeve_name)


def generate_s4_mom_pullback_events(
    panels: dict[str, pd.DataFrame],
    mom_pct_thresh: float = 0.75,
    ret3_thresh: float = -0.05,
    max_dv_z20: float = 1.5,
    hold_bars: int = 20,
    sleeve_name: str = "S4_mom_pullback_20d",
) -> list[EventCandidate]:
    """Causal momentum-leader quiet pullback in secular uptrend."""
    elig = panels["eligible"].astype(bool)
    mats = _compute_causal_matrices(panels)
    cl = mats["cl"]
    mom_rank = mats["mom_126_21_rank"]
    sma_200 = mats["sma_200"]
    ret_3d = mats["ret_3d"]
    dv_z20 = mats["dv_z_20"]

    trigger = (
        elig
        & mom_rank.ge(mom_pct_thresh)
        & cl.gt(sma_200)
        & ret_3d.le(ret3_thresh)
        & dv_z20.notna()
        & dv_z20.le(max_dv_z20)
    ).fillna(False)

    score_df = mom_rank - 5.0 * ret_3d
    mr_np = mom_rank.to_numpy(dtype=float)
    r3_np = ret_3d.to_numpy(dtype=float)
    dv_np = dv_z20.to_numpy(dtype=float)
    col_map = {c: j for j, c in enumerate(trigger.columns)}

    def _reason(tk: str, p: int) -> str:
        j = col_map[tk]
        return f"mom_pct={mr_np[p, j]:.2f},ret3={r3_np[p, j]*100:.1f}%,dv_z20={dv_np[p, j]:.2f}"

    return _collect_events(trigger, score_df, _reason, hold_bars, sleeve_name)


def generate_s2_sector_20d(
    panels: dict[str, pd.DataFrame],
    vol_z_thresh: float = 2.5,
    min_ret_1d: float = 0.02,
    rel_sector_thresh: float = 0.02,
    hold_bars: int = 20,
    sleeve_name: str = "S2_sector_20d",
) -> list[EventCandidate]:
    """Broad sector-confirmed abnormal volume breakout (20d hold) for V4_G ML candidate pool."""
    elig = panels["eligible"].astype(bool)
    mats = _compute_causal_matrices(panels)
    cl = mats["cl"]
    dv_z20 = mats["dv_z_20"]
    ret_1d = mats["ret_1d"]
    close_loc = mats["close_loc"]
    sma_50 = mats["sma_50"]
    rel_sec = mats["rel_sector_ret_1d"]

    trigger = (
        elig
        & dv_z20.ge(vol_z_thresh)
        & ret_1d.ge(min_ret_1d)
        & close_loc.ge(0.70)
        & cl.gt(sma_50)
        & rel_sec.ge(rel_sector_thresh)
    ).fillna(False)

    score_df = dv_z20.copy()
    dv_np = dv_z20.to_numpy(dtype=float)
    rel_np = rel_sec.to_numpy(dtype=float)
    col_map = {c: j for j, c in enumerate(trigger.columns)}

    def _reason(tk: str, p: int) -> str:
        j = col_map[tk]
        return f"dv_z20={dv_np[p, j]:.2f},rel_sec={rel_np[p, j]*100:.1f}%"

    return _collect_events(trigger, score_df, _reason, hold_bars, sleeve_name)


def extract_causal_event_features(
    events: list[EventCandidate],
    panels: dict[str, pd.DataFrame],
    form4_purchases: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Extract 13 strictly causal numeric features at each event's signal_date t."""
    del form4_purchases  # Reserved; sleeve indicator captures Form 4 cluster origin causally.
    if not events:
        return pd.DataFrame(columns=list(FEATURE_COLUMNS))

    mats = _compute_causal_matrices(panels)
    cal = pd.DatetimeIndex(panels["eligible"].index)
    date_to_pos = {d: i for i, d in enumerate(cal)}
    eq_cols = list(panels["eligible"].columns)
    col_to_pos = {c: j for j, c in enumerate(eq_cols)}

    # Convert matrices to numpy once for fast event lookup
    mat_np = {
        k: mats[k].to_numpy(dtype=float)
        for k in (
            "dv_z_20",
            "dv_z_60",
            "gap_1d",
            "close_loc",
            "rel_sector_ret_1d",
            "mom_126_21_rank",
            "ret_3d",
            "dist_200d_sma",
            "lag_vol_20",
        )
    }
    spy_vol_np = mats["spy_vol_20"].to_numpy(dtype=float)
    spy_tr_np = mats["spy_trend_200"].to_numpy(dtype=float)

    rows: list[dict[str, float]] = []
    for ev in events:
        sd = pd.Timestamp(ev.signal_date).normalize()
        p = date_to_pos.get(sd)
        j = col_to_pos.get(ev.ticker)
        if p is None or j is None:
            row = {col: np.nan for col in FEATURE_COLUMNS}
            row["is_s1"] = 1.0 if ev.sleeve.startswith("S1") else 0.0
            row["is_s4"] = 1.0 if ev.sleeve.startswith("S4") else 0.0
            rows.append(row)
            continue
        rows.append(
            {
                "dv_z_20": float(mat_np["dv_z_20"][p, j]),
                "dv_z_60": float(mat_np["dv_z_60"][p, j]),
                "gap_1d": float(mat_np["gap_1d"][p, j]),
                "close_loc": float(mat_np["close_loc"][p, j]),
                "rel_sector_ret_1d": float(mat_np["rel_sector_ret_1d"][p, j]),
                "mom_126_21_rank": float(mat_np["mom_126_21_rank"][p, j]),
                "ret_3d": float(mat_np["ret_3d"][p, j]),
                "dist_200d_sma": float(mat_np["dist_200d_sma"][p, j]),
                "lag_vol_20": float(mat_np["lag_vol_20"][p, j]),
                "spy_vol_20": float(spy_vol_np[p]),
                "spy_trend_200": float(spy_tr_np[p]),
                "is_s1": 1.0 if ev.sleeve.startswith("S1") else 0.0,
                "is_s4": 1.0 if ev.sleeve.startswith("S4") else 0.0,
            }
        )

    return pd.DataFrame(rows, columns=list(FEATURE_COLUMNS))
