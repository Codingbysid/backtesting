"""Treasury coupon-equivalent cash proxy with ACT/365-366 accrual."""

from __future__ import annotations

import calendar as pycalendar
from pathlib import Path

import numpy as np
import pandas as pd

from src.event_alpha_v71.cash import known_rate_on_sessions, load_treasury_coupon_rates
from src.event_alpha_v72.config import CASH_HAIRCUT, ROOT

RATE_DIR = ROOT / "outputs" / "event_v71" / "rates"


def actual_actual_fraction(start, end):
    start = pd.Timestamp(start).normalize()
    end = pd.Timestamp(end).normalize()
    if end < start:
        raise ValueError("Negative accrual interval")
    cursor = start
    fraction = 0.0
    while cursor < end:
        boundary = pd.Timestamp(year=cursor.year + 1, month=1, day=1)
        stop = min(end, boundary)
        denominator = 366 if pycalendar.isleap(cursor.year) else 365
        fraction += (stop - cursor).days / denominator
        cursor = stop
    return float(fraction)


def cash_and_benchmark_returns(known_annual_rates, sessions, haircut=CASH_HAIRCUT):
    sessions = pd.DatetimeIndex(sessions)
    rates = pd.Series(known_annual_rates).reindex(sessions)
    if not np.isfinite(rates.to_numpy()).all():
        raise ValueError("Incomplete rate history")
    fractions = np.zeros(len(sessions))
    for i in range(len(sessions) - 1):
        fractions[i] = actual_actual_fraction(sessions[i], sessions[i + 1])
    # Terminal session has no subsequent valuation interval.
    risk_free = rates.to_numpy() * fractions
    credited = np.maximum(rates.to_numpy() - haircut, 0.0) * fractions
    return pd.DataFrame(
        {
            "year_fraction": fractions,
            "risk_free_return": risk_free,
            "credited_cash_return": credited,
        },
        index=sessions,
    )


def load_known_rates(calendar: pd.DatetimeIndex) -> pd.Series:
    rates = load_treasury_coupon_rates(RATE_DIR)
    return known_rate_on_sessions(rates, calendar)


def cash_interest_amount(investable_cash, known_annual_rate, start, end, annual_haircut=CASH_HAIRCUT):
    if investable_cash < 0:
        raise ValueError("Negative balances require financing accounting")
    if not np.isfinite(known_annual_rate):
        raise ValueError("Missing known annual rate")
    rate = max(float(known_annual_rate) - float(annual_haircut), 0.0)
    return float(investable_cash * rate * actual_actual_fraction(start, end))
