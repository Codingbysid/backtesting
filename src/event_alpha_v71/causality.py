"""Causal event exclusion. Future realized events do not block earlier sessions."""

from __future__ import annotations

from collections import defaultdict

import pandas as pd


def causal_event_window_mask(calendar, events, after: int = 5) -> dict[str, set]:
    calendar = pd.DatetimeIndex(calendar)
    position = {pd.Timestamp(day).normalize(): i for i, day in enumerate(calendar)}
    blocked: dict[str, set] = defaultdict(set)
    for event in events:
        known_date = pd.Timestamp(event.signal_date).normalize()
        i = position.get(known_date)
        if i is None:
            continue
        last = min(len(calendar) - 1, i + after)
        blocked[event.ticker].update(range(i, last + 1))
    return dict(blocked)


def legacy_event_window_mask(calendar, events, before: int = 5, after: int = 5) -> dict[str, set]:
    """V7 mask, retained only to measure how many decisions the lookahead changed."""
    blocked: dict[str, set] = {}
    pos = {pd.Timestamp(day).normalize(): i for i, day in enumerate(calendar)}
    for event in events:
        day = pd.Timestamp(event.signal_date).normalize()
        if day not in pos:
            continue
        i = pos[day]
        lo = max(0, i - before)
        hi = min(len(calendar) - 1, i + after)
        blocked.setdefault(event.ticker, set()).update(range(lo, hi + 1))
    return blocked
