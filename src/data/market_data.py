"""Market data ingestion via yfinance and strict next-bar Open-to-Open alignment."""

from typing import Sequence, Tuple

import pandas as pd
import yfinance as yf


def fetch_ohlcv(
    tickers: Sequence[str],
    start_date: str,
    end_date: str,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Download daily adjusted Open and Close prices via yfinance.

    Handles both single-ticker and multi-ticker MultiIndex columns cleanly and
    returns tz-naive `(opens, closes)` DataFrames sorted by trading date.
    """
    unique_tickers = list(dict.fromkeys(tickers))
    if not unique_tickers:
        raise ValueError("tickers must be non-empty.")

    end_buffer = (pd.Timestamp(end_date) + pd.Timedelta(days=21)).strftime("%Y-%m-%d")
    raw = yf.download(
        unique_tickers,
        start=start_date,
        end=end_buffer,
        interval="1d",
        auto_adjust=True,
        progress=False,
    )
    if raw.empty:
        raise RuntimeError(f"yfinance returned empty data for {unique_tickers}.")

    if isinstance(raw.columns, pd.MultiIndex):
        opens = raw["Open"][unique_tickers].copy()
        closes = raw["Close"][unique_tickers].copy()
    else:
        opens = raw[["Open"]].copy()
        closes = raw[["Close"]].copy()
        opens.columns = unique_tickers
        closes.columns = unique_tickers

    opens.index = pd.to_datetime(opens.index).tz_localize(None)
    closes.index = pd.to_datetime(closes.index).tz_localize(None)
    opens = opens.sort_index().ffill()
    closes = closes.sort_index().ffill()
    return opens, closes


def compute_next_open_returns(
    opens: pd.DataFrame,
    decision_dates: pd.DatetimeIndex,
) -> pd.DataFrame:
    """
    Compute strict next-bar Open-to-Open returns for each decision timestamp.

    For each decision date `d_t`, positions enter at the Open of the first trading
    day strictly after `d_t` and exit at the Open of the first trading day strictly
    after `d_{t+1}`. The resulting return is indexed at `d_t` so weights generated
    from prices up to `d_t`'s close never observe same-bar or intra-bar returns.
    """
    clean_opens = opens.copy()
    clean_opens.index = pd.to_datetime(clean_opens.index).tz_localize(None)
    clean_opens = clean_opens.sort_index().ffill()

    trading_days = clean_opens.index
    dates = pd.DatetimeIndex(decision_dates).sort_values().unique()

    records = []
    valid_dates = []
    for i in range(len(dates) - 1):
        d_curr = dates[i]
        d_next = dates[i + 1]
        entry_pos = trading_days.searchsorted(d_curr, side="right")
        exit_pos = trading_days.searchsorted(d_next, side="right")
        if (
            entry_pos >= len(trading_days)
            or exit_pos >= len(trading_days)
            or exit_pos <= entry_pos
        ):
            continue
        ret = (clean_opens.iloc[exit_pos] / clean_opens.iloc[entry_pos]) - 1.0
        records.append(ret)
        valid_dates.append(d_curr)

    return pd.DataFrame(records, index=pd.DatetimeIndex(valid_dates))


def fetch_next_open_returns(
    tickers: Sequence[str],
    start_date: str,
    end_date: str,
    frequency: str = "W-FRI",
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Fetch historical prices and return `(decision_closes, next_open_returns)`.

    `decision_closes` contains end-of-bar closing prices up to `end_date` for
    strategy signal generation; `next_open_returns` contains the strictly causal
    next-bar Open-to-Open returns aligned to each decision date.
    """
    opens, closes = fetch_ohlcv(tickers, start_date=start_date, end_date=end_date)
    closes_in_range = closes.loc[: pd.Timestamp(end_date)]

    decision_closes = closes_in_range.resample(frequency).last().dropna()
    next_open_returns = compute_next_open_returns(opens, decision_closes.index)
    aligned_closes = decision_closes.loc[next_open_returns.index]
    return aligned_closes, next_open_returns
