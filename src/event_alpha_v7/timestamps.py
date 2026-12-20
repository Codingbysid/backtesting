"""Causal SEC signal dates with an exchange-close cutoff. Does not edit V6 caches."""

from __future__ import annotations

from zoneinfo import ZoneInfo

import pandas as pd

from src.event_alpha_v7.calendar import cutoff_et

UTC = ZoneInfo("UTC")
ET = ZoneInfo("America/New_York")


def assign_exchange_signal_dates(df: pd.DataFrame, trading_calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """Signal on the session if acceptance is strictly before close minus 15 minutes.

    Missing acceptance timestamps use the next trading day after FILING_DATE.
    """
    if df.empty:
        return df.copy()
    cal = pd.DatetimeIndex(trading_calendar).sort_values().unique()
    cal_set = set(cal)

    def next_day(day: pd.Timestamp):
        pos = cal.searchsorted(day, side="right")
        return cal[pos] if pos < len(cal) else None

    def on_or_next(day: pd.Timestamp):
        if day in cal_set:
            return day
        return next_day(day)

    signals = []
    exact = []
    for row in df.itertuples(index=False):
        acc = getattr(row, "acceptance_utc", None)
        filing = pd.Timestamp(getattr(row, "FILING_DATE")).normalize()
        if pd.notna(acc) and str(acc).strip():
            try:
                ts = pd.Timestamp(str(acc))
                if ts.tzinfo is None:
                    ts = ts.tz_localize(UTC)
                ts_et = ts.tz_convert(ET)
                day = pd.Timestamp(ts_et.date())
                if day in cal_set and ts_et.time() < cutoff_et(day):
                    signals.append(day)
                elif day in cal_set:
                    signals.append(next_day(day))
                else:
                    signals.append(on_or_next(day))
                exact.append(True)
                continue
            except Exception:
                pass
        signals.append(next_day(filing))
        exact.append(False)

    out = df.copy()
    out["signal_date"] = pd.to_datetime(signals)
    out["has_exact_acceptance_ts"] = exact
    sort_cols = ["signal_date"]
    if "ACCESSION_NUMBER" in out.columns:
        sort_cols.append("ACCESSION_NUMBER")
    return out.dropna(subset=["signal_date"]).sort_values(sort_cols).reset_index(drop=True)
