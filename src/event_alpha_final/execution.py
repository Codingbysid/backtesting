"""Paper execution helpers. Costs match the frozen V9 model."""

from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

import pandas as pd

from src.event_alpha_v7.calendar import cutoff_et, is_early_close

ET = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")
EQUITY_COST = Decimal("0.0015")
ETF_COST = Decimal("0.0005")
OPEN_TIME = time(9, 30)


def execution_fee(notional, is_etf):
    rate = ETF_COST if is_etf else EQUITY_COST
    return abs(Decimal(str(notional))) * rate


def session_close_et(day) -> time:
    return time(13, 0) if is_early_close(pd.Timestamp(day)) else time(16, 0)


def decision_cutoff_et(day) -> time:
    return cutoff_et(pd.Timestamp(day))


def next_session(calendar, day):
    calendar = pd.DatetimeIndex(calendar).sort_values()
    day = pd.Timestamp(day).normalize()
    pos = calendar.searchsorted(day, side="right")
    if pos >= len(calendar):
        return None
    return pd.Timestamp(calendar[pos])


def previous_session(calendar, day):
    calendar = pd.DatetimeIndex(calendar).sort_values()
    day = pd.Timestamp(day).normalize()
    pos = calendar.searchsorted(day, side="left") - 1
    if pos < 0:
        return None
    return pd.Timestamp(calendar[pos])


def xnys_calendar(start, end):
    import exchange_calendars as xcals

    cal = xcals.get_calendar("XNYS")
    sessions = cal.sessions_in_range(pd.Timestamp(start), pd.Timestamp(end))
    return pd.DatetimeIndex(sessions).tz_localize(None).normalize()


def is_session(day) -> bool:
    day = pd.Timestamp(day).normalize()
    sessions = xnys_calendar(day - pd.Timedelta(days=7), day + pd.Timedelta(days=7))
    return day in set(sessions)


def market_phase(now=None):
    now = datetime.now(tz=ET) if now is None else now.astimezone(ET)
    day = pd.Timestamp(now.date())
    if not is_session(day):
        return "CLOSED"
    if now.time() < OPEN_TIME:
        return "PREOPEN"
    if now.time() < session_close_et(day):
        return "OPEN"
    return "POSTCLOSE"


def utc_now_iso() -> str:
    return datetime.now(tz=UTC).replace(microsecond=0).isoformat()


def to_ist(utc_text: str) -> str:
    ts = pd.Timestamp(utc_text)
    if ts.tzinfo is None:
        ts = ts.tz_localize(UTC)
    return ts.tz_convert("Asia/Kolkata").isoformat()
