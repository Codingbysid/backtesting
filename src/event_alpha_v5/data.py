"""OHLCV panel builder for the V5 expanded universe."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf

from src.event_alpha.config import BENCHMARK_TICKER, SECTOR_ETFS, EventAlphaConfig


def fetch_or_load_v5_ohlcv(
    tickers: list[str],
    cfg: EventAlphaConfig,
    cache_path: Path = Path("outputs/event_alpha_v5/ohlcv_sp500_2016_2026.parquet"),
    force_refresh: bool = False,
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    download_tickers = list(dict.fromkeys(list(tickers) + list(SECTOR_ETFS) + [BENCHMARK_TICKER]))
    if cache_path.exists() and not force_refresh:
        wide = pd.read_parquet(cache_path)
        wide.index = pd.to_datetime(wide.index).tz_localize(None).normalize()
    else:
        parts: list[pd.DataFrame] = []
        batch_size = 40
        for i in range(0, len(download_tickers), batch_size):
            batch = download_tickers[i : i + batch_size]
            raw = yf.download(
                batch,
                start=cfg.start_date,
                end=cfg.end_date,
                auto_adjust=True,
                progress=False,
                group_by="ticker",
                threads=True,
            )
            for t in batch:
                try:
                    sub = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
                    if sub is None or sub.empty or not {"Open", "High", "Low", "Close", "Volume"}.issubset(sub.columns):
                        continue
                    sub = sub.copy()
                    sub.index = pd.to_datetime(sub.index).tz_localize(None).normalize()
                    sub = sub[~sub.index.duplicated(keep="last")].sort_index()
                    parts.append(
                        pd.DataFrame(
                            {
                                f"open_{t}": pd.to_numeric(sub["Open"], errors="coerce"),
                                f"high_{t}": pd.to_numeric(sub["High"], errors="coerce"),
                                f"low_{t}": pd.to_numeric(sub["Low"], errors="coerce"),
                                f"close_{t}": pd.to_numeric(sub["Close"], errors="coerce"),
                                f"volume_{t}": pd.to_numeric(sub["Volume"], errors="coerce"),
                            },
                            index=sub.index,
                        )
                    )
                except Exception:
                    continue
        if not parts:
            raise RuntimeError("V5 OHLCV download returned no tickers")
        wide = pd.concat(parts, axis=1).sort_index()
        wide = wide.loc[:, ~wide.columns.duplicated(keep="first")]
        tmp = cache_path.with_suffix(".tmp.parquet")
        wide.to_parquet(tmp)
        tmp.replace(cache_path)

    spy_ok = wide["open_SPY"].gt(0) & wide["close_SPY"].gt(0)
    calendar = wide.index[spy_ok].sort_values().unique()
    available = [t for t in download_tickers if f"open_{t}" in wide.columns and f"close_{t}" in wide.columns]
    panels: dict[str, pd.DataFrame] = {}
    for field in ("open", "high", "low", "close", "volume"):
        panels[field] = pd.DataFrame(
            {t: wide.reindex(calendar)[f"{field}_{t}"].to_numpy(dtype="float32") for t in available},
            index=calendar,
        )
    eq_cols = [t for t in tickers if t in available]
    close_eq = panels["close"][eq_cols]
    vol_eq = panels["volume"][eq_cols]
    open_eq = panels["open"][eq_cols]
    lag_adv20 = (close_eq * vol_eq).shift(1).rolling(20, min_periods=10).median()
    lag_px = close_eq.shift(1)
    elig = (
        close_eq.gt(0.0)
        & open_eq.gt(0.0)
        & lag_px.ge(cfg.min_lagged_price)
        & lag_adv20.ge(cfg.min_lagged_adv_usd)
    ).fillna(False)
    panels["eligible"] = elig
    panels["lag_adv20"] = lag_adv20
    missing = [t for t in download_tickers if t not in available]
    audit = {
        "n_sessions": int(len(calendar)),
        "start_date": str(calendar.min().date()),
        "end_date": str(calendar.max().date()),
        "n_equities_requested": int(len(tickers)),
        "n_equities_available": int(len(eq_cols)),
        "missing_tickers": missing,
        "avg_daily_eligible_equities": round(float(elig.sum(axis=1).mean()), 2),
    }
    return panels, audit


def apply_date_added_filter(eligible: pd.DataFrame, universe: pd.DataFrame) -> pd.DataFrame:
    """Block names before Wikipedia Date added. Missing dates stay eligible."""
    out = eligible.copy()
    added = {
        str(r.ticker): pd.Timestamp(r.date_added)
        for r in universe.itertuples(index=False)
        if pd.notna(r.date_added)
    }
    for ticker, dt in added.items():
        if ticker not in out.columns:
            continue
        out.loc[out.index < dt, ticker] = False
    return out
