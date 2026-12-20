"""XNYS early-close calendar used only by V7 timestamp correction.

Dates come from the XNYS calendar in exchange_calendars. Early-close sessions
end at 13:00 America/New_York. The causal cutoff is the actual close minus
15 minutes: 15:45 on a regular session and 12:45 on an early close.
"""

from __future__ import annotations

from datetime import time

import pandas as pd

# XNYS sessions that close at 13:00 ET, 2016-2026.
EARLY_CLOSES = frozenset(
    pd.Timestamp(d)
    for d in (
        "2016-11-25",
        "2017-07-03",
        "2017-11-24",
        "2018-07-03",
        "2018-11-23",
        "2018-12-24",
        "2019-07-03",
        "2019-11-29",
        "2019-12-24",
        "2020-11-27",
        "2020-12-24",
        "2021-11-26",
        "2022-11-25",
        "2023-07-03",
        "2023-11-24",
        "2024-07-03",
        "2024-11-29",
        "2024-12-24",
        "2025-07-03",
        "2025-11-28",
        "2025-12-24",
        "2026-11-27",
        "2026-12-24",
    )
)

REGULAR_CUTOFF = time(15, 45)
EARLY_CUTOFF = time(12, 45)


def is_early_close(day: pd.Timestamp) -> bool:
    return pd.Timestamp(day).normalize() in EARLY_CLOSES


def cutoff_et(day: pd.Timestamp) -> time:
    return EARLY_CUTOFF if is_early_close(day) else REGULAR_CUTOFF
