"""2016-2026 OHLCV loader and strictly lagged liquidity eligibility mask."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf

from src.event_alpha.config import ALL_DOWNLOAD_TICKERS, EQUITY_UNIVERSE, EventAlphaConfig


def fetch_or_load_event_ohlcv(
    cfg: EventAlphaConfig,
    cache_path: Path = Path("outputs/event_alpha/ohlcv_2016_2026.parquet"),
    force_refresh: bool = False,
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    """
    Download or load 2016-2026 adjusted daily Open, High, Low, Close, Volume for equities & ETFs.
    Returns (dict of DataFrames aligned on SPY trading calendar, data quality metadata).
    """
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_path.exists() and not force_refresh:
        wide = pd.read_parquet(cache_path)
        wide.index = pd.to_datetime(wide.index).tz_localize(None).normalize()
    else:
        tickers = list(ALL_DOWNLOAD_TICKERS)
        parts: list[pd.DataFrame] = []
        batch_size = 35
        for i in range(0, len(tickers), batch_size):
            batch = tickers[i : i + batch_size]
            raw = yf.download(
                batch,
                start=cfg.start_date,
                end=cfg.end_date,
                auto_adjust=True,
                progress=False,
                group_by="ticker",
            )
            for t in batch:
                try:
                    sub = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
                    if sub is None or sub.empty or not {"Open", "High", "Low", "Close", "Volume"}.issubset(sub.columns):
                        continue
                    sub = sub.copy()
                    sub.index = pd.to_datetime(sub.index).tz_localize(None).normalize()
                    sub = sub[~sub.index.duplicated(keep="last")].sort_index()
                    df_t = pd.DataFrame(
                        {
                            f"open_{t}": pd.to_numeric(sub["Open"], errors="coerce"),
                            f"high_{t}": pd.to_numeric(sub["High"], errors="coerce"),
                            f"low_{t}": pd.to_numeric(sub["Low"], errors="coerce"),
                            f"close_{t}": pd.to_numeric(sub["Close"], errors="coerce"),
                            f"volume_{t}": pd.to_numeric(sub["Volume"], errors="coerce"),
                        },
                        index=sub.index,
                    )
                    parts.append(df_t)
                except Exception:
                    continue
        wide = pd.concat(parts, axis=1).sort_index()
        wide = wide.loc[:, ~wide.columns.duplicated(keep="first")]
        tmp = cache_path.with_suffix(".tmp.parquet")
        wide.to_parquet(tmp)
        tmp.replace(cache_path)

    spy_ok = wide["open_SPY"].gt(0) & wide["close_SPY"].gt(0)
    calendar = wide.index[spy_ok].sort_values().unique()

    available_tickers = [t for t in ALL_DOWNLOAD_TICKERS if f"open_{t}" in wide.columns and f"close_{t}" in wide.columns]
    fields = ("open", "high", "low", "close", "volume")
    panels: dict[str, pd.DataFrame] = {}
    for f in fields:
        mat = pd.DataFrame(
            {t: wide.reindex(calendar)[f"{f}_{t}"].to_numpy(dtype=float) for t in available_tickers},
            index=calendar,
        )
        panels[f] = mat

    # Strictly lagged liquidity eligibility (uses bars <= t-1 only)
    eq_cols = [t for t in EQUITY_UNIVERSE if t in available_tickers]
    c_eq = panels["close"][eq_cols]
    v_eq = panels["volume"][eq_cols]
    o_eq = panels["open"][eq_cols]
    lag_adv20 = (c_eq * v_eq).shift(1).rolling(20, min_periods=10).median()
    lag_px = c_eq.shift(1)
    elig = (
        c_eq.gt(0.0)
        & o_eq.gt(0.0)
        & lag_px.ge(cfg.min_lagged_price)
        & lag_adv20.ge(cfg.min_lagged_adv_usd)
    ).fillna(False)
    panels["eligible"] = elig
    panels["lag_adv20"] = lag_adv20

    missing_tickers = [t for t in ALL_DOWNLOAD_TICKERS if t not in available_tickers]
    eq_cov = panels["close"][eq_cols].notna().mean()
    audit = {
        "n_sessions": int(len(calendar)),
        "start_date": str(calendar.min().date()),
        "end_date": str(calendar.max().date()),
        "n_equities_available": int(len(eq_cols)),
        "missing_tickers": missing_tickers,
        "partial_history_tickers": {t: round(float(eq_cov[t]), 4) for t in eq_cols if eq_cov[t] < 0.99},
        "avg_daily_eligible_equities": round(float(elig.sum(axis=1).mean()), 2),
        "survivorship_note": (
            "Equity universe consists of 121 contemporary liquid US sector leaders downloaded via yfinance; "
            "delisted historical constituents are excluded and must be factored into bias assessment."
        ),
    }
    return panels, audit
