"""Conservative exchange-calendar point-in-time filing availability & selector."""

from __future__ import annotations

from datetime import time
from zoneinfo import ZoneInfo

import pandas as pd

from src.event_alpha_v7.calendar import EARLY_CLOSES as V7_EARLY_CLOSES

UTC = ZoneInfo("UTC")
ET = ZoneInfo("America/New_York")

# Extend V7 XNYS early closes (13:00 ET) backwards to 2013 for SEC history mapping.
EARLY_CLOSES_2013_2026: frozenset[pd.Timestamp] = frozenset(
    V7_EARLY_CLOSES
    | frozenset(
        pd.Timestamp(d)
        for d in (
            "2013-07-03",
            "2013-11-29",
            "2013-12-24",
            "2014-07-03",
            "2014-11-28",
            "2014-12-24",
            "2015-11-27",
            "2015-12-24",
        )
    )
)

MARKET_OPEN_ET = time(9, 30)
REGULAR_CLOSE_ET = time(16, 0)
EARLY_CLOSE_ET = time(13, 0)


def session_close_et(day: pd.Timestamp) -> time:
    return EARLY_CLOSE_ET if pd.Timestamp(day).normalize() in EARLY_CLOSES_2013_2026 else REGULAR_CLOSE_ET


def session_open_utc(day: pd.Timestamp) -> pd.Timestamp:
    d = pd.Timestamp(day).normalize()
    return pd.Timestamp(year=d.year, month=d.month, day=d.day, hour=9, minute=30, tz=ET).tz_convert(UTC)


def session_close_utc(day: pd.Timestamp) -> pd.Timestamp:
    d = pd.Timestamp(day).normalize()
    ct = session_close_et(d)
    return pd.Timestamp(year=d.year, month=d.month, day=d.day, hour=ct.hour, minute=ct.minute, tz=ET).tz_convert(UTC)


def build_xnys_calendar(start: str = "2013-01-01", end: str = "2027-01-15") -> pd.DatetimeIndex:
    """Return sorted XNYS trading calendar (using exchange_calendars if available, else business days minus US holidays)."""
    try:
        import exchange_calendars as xcals  # type: ignore

        cal = xcals.get_calendar("XNYS", start=start, end=end)
        return pd.DatetimeIndex(cal.sessions).tz_localize(None).normalize()
    except Exception:
        from pandas.tseries.holiday import USFederalHolidayCalendar
        from pandas.tseries.offsets import CustomBusinessDay

        cbd = CustomBusinessDay(calendar=USFederalHolidayCalendar())
        return pd.date_range(start=start, end=end, freq=cbd).normalize()


def resolve_known_at_utc(acceptance_utc: object, filing_date: object) -> tuple[pd.Timestamp | pd.NaT, bool]:
    """Return (known_at_utc, has_exact_acceptance_ts) with conservative fallback on missing acceptance."""
    if pd.notna(acceptance_utc) and str(acceptance_utc).strip():
        try:
            ts = pd.Timestamp(str(acceptance_utc))
            if ts.tzinfo is None:
                ts = ts.tz_localize(UTC)
            else:
                ts = ts.tz_convert(UTC)
            return ts, True
        except Exception:
            pass
    if pd.notna(filing_date):
        fd = pd.Timestamp(filing_date).normalize()
        # Conservative proxy when acceptance timestamp is missing: end of filing calendar day ET.
        ts = pd.Timestamp(year=fd.year, month=fd.month, day=fd.day, hour=23, minute=59, second=59, tz=ET).tz_convert(UTC)
        return ts, False
    return pd.NaT, False


def map_filing_availability(
    known_at_utc: pd.Timestamp,
    trading_calendar: pd.DatetimeIndex,
) -> dict[str, pd.Timestamp | None]:
    """Map filing known_at_utc to decision_date (1 full completed session) and earliest execution_date (next open).

    Example:
      - Available Monday 17:00 ET (after close): Tuesday is the 1st full completed session
        (`decision_date = Tuesday`), earliest execution is Wednesday 09:30 ET open.
      - Available Monday 08:00 ET (strictly before 09:30 ET open): Monday itself is the
        1st full completed session (`decision_date = Monday`), earliest execution is Tuesday 09:30 ET open.
      - Available Monday 11:00 ET (intraday): Tuesday is the 1st full completed session,
        earliest execution is Wednesday 09:30 ET open.
    """
    if pd.isna(known_at_utc):
        return {"decision_date": None, "decision_close_utc": None, "execution_date": None, "execution_timestamp_utc": None}
    ts = pd.Timestamp(known_at_utc)
    ts = ts.tz_localize(UTC) if ts.tzinfo is None else ts.tz_convert(UTC)
    ts_et = ts.tz_convert(ET)
    day = pd.Timestamp(ts_et.date())
    cal = trading_calendar

    # Strictly before open on a trading session -> that session itself is one full completed observation session.
    pos = int(cal.searchsorted(day, side="left"))
    is_trading_day = pos < len(cal) and cal[pos] == day
    if is_trading_day and ts_et.time() < MARKET_OPEN_ET:
        dec_pos = pos
    elif is_trading_day:
        dec_pos = pos + 1
    else:
        # Weekend or holiday: next trading day is pos
        dec_pos = pos

    exec_pos = dec_pos + 1
    if dec_pos >= len(cal) or exec_pos >= len(cal):
        return {"decision_date": None, "decision_close_utc": None, "execution_date": None, "execution_timestamp_utc": None}

    dec_dt = cal[dec_pos]
    exec_dt = cal[exec_pos]
    dec_close = session_close_utc(dec_dt)
    exec_ts = session_open_utc(exec_dt)
    assert ts < dec_close < exec_ts, f"PIT violation: known={ts}, dec_close={dec_close}, exec={exec_ts}"
    return {
        "decision_date": dec_dt,
        "decision_close_utc": dec_close,
        "execution_date": exec_dt,
        "execution_timestamp_utc": exec_ts,
    }


def annotate_filings_pit(filings: pd.DataFrame, trading_calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """Attach known_at_utc, has_exact_acceptance_ts, decision_date, execution_date, and execution_timestamp_utc."""
    if filings.empty:
        return filings.copy()
    cal = pd.DatetimeIndex(trading_calendar).sort_values().unique()
    known_list = []
    exact_list = []
    dec_list = []
    dec_close_list = []
    exec_list = []
    exec_ts_list = []
    for row in filings.itertuples(index=False):
        k, ex = resolve_known_at_utc(getattr(row, "acceptance_utc", None), getattr(row, "filing_date", None))
        m = map_filing_availability(k, cal)
        known_list.append(k)
        exact_list.append(ex)
        dec_list.append(m["decision_date"])
        dec_close_list.append(m["decision_close_utc"])
        exec_list.append(m["execution_date"])
        exec_ts_list.append(m["execution_timestamp_utc"])
    out = filings.copy()
    out["known_at"] = pd.to_datetime(known_list, utc=True)
    out["has_exact_acceptance_ts"] = exact_list
    out["decision_date"] = pd.to_datetime(dec_list)
    out["decision_close_utc"] = pd.to_datetime(dec_close_list, utc=True)
    out["execution_date"] = pd.to_datetime(exec_list)
    out["execution_timestamp_utc"] = pd.to_datetime(exec_ts_list, utc=True)
    return out


def facts_known_at(facts: pd.DataFrame, decision_timestamp) -> pd.DataFrame:
    """Select latest filing version of each fact strictly known on or before decision_timestamp (UTC)."""
    decision = pd.Timestamp(decision_timestamp)
    if decision.tzinfo is None:
        raise ValueError("Timezone-aware timestamp required")
    decision = decision.tz_convert("UTC")

    data = facts.copy()
    data["known_at"] = pd.to_datetime(data["known_at"], utc=True, errors="coerce")
    data = data.loc[data["known_at"].notna() & data["known_at"].le(decision)]
    keys = ["issuer_id", "concept", "period_start", "period_end", "unit", "scope"]
    available_keys = [k for k in keys if k in data.columns]
    if data.empty:
        return data
    return (
        data.sort_values(["known_at", "accession_number"])
        .drop_duplicates(available_keys, keep="last")
        .copy()
    )
