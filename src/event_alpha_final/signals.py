"""Frozen V9 equity signals: S1, S2 with sector-vol filter, and S4."""

from __future__ import annotations

import pandas as pd

from src.event_alpha_v7.benchmark import build_v6_f, f_filter


HOLD = {"S1": 60, "S2": 20, "S4": 20}
SLEEVE_NAMES = {
    "S1_form4_cluster_60d": "S1",
    "S2_earn_20d": "S2",
    "S4_mom_pullback_20d": "S4",
}


def generate_equity_events(bundle, corrected=True):
    built = build_v6_f(bundle, corrected=corrected)
    for event in built["s1"]:
        if int(event.hold_bars) != 60:
            raise ValueError("S1 holding period changed")
    for event in built["s2_f"]:
        if int(event.hold_bars) != 20:
            raise ValueError("S2 holding period changed")
    for event in built["s4"]:
        if int(event.hold_bars) != 20:
            raise ValueError("S4 holding period changed")
    return built


def apply_s2_filter(panels, s2):
    return f_filter(panels, s2)


def event_records(events, calendar):
    from src.event_alpha_final.execution import xnys_calendar

    calendar = pd.DatetimeIndex(calendar)
    if len(calendar):
        extra = xnys_calendar(calendar[-1] + pd.Timedelta(days=1), calendar[-1] + pd.Timedelta(days=10))
        extra = [day for day in extra if day > calendar[-1]]
        if extra:
            calendar = pd.DatetimeIndex(list(calendar) + [extra[0]])
    rows = []
    for event in events:
        signal = pd.Timestamp(event.signal_date).normalize()
        pos = calendar.searchsorted(signal, side="right")
        eligible = pd.Timestamp(calendar[pos]) if pos < len(calendar) else None
        expiry = None
        if eligible is not None:
            exit_pos = pos + int(event.hold_bars)
            if exit_pos < len(calendar):
                expiry = pd.Timestamp(calendar[exit_pos])
        sleeve = SLEEVE_NAMES.get(event.sleeve, event.sleeve)
        rows.append(
            {
                "ticker": event.ticker,
                "sleeve": sleeve,
                "sleeve_name": event.sleeve,
                "signal_session": str(signal.date()),
                "eligible_session": None if eligible is None else str(eligible.date()),
                "expiry_session": None if expiry is None else str(expiry.date()),
                "score": float(event.score),
                "reason": event.reason,
                "hold_sessions": int(event.hold_bars),
            }
        )
    return rows
