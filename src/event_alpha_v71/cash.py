"""Point-in-time cash yield. FRED DTB3 was unreachable, so official Treasury bill coupons are used."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from src.event_alpha_v71.config import CASH_HAIRCUT, ROOT

RATE_DIR = ROOT / "outputs" / "event_v71" / "rates"


def cash_interest_amount(
    investable_cash,
    known_annual_rate,
    calendar_days,
    annual_haircut=CASH_HAIRCUT,
    day_basis=360,
):
    if investable_cash < 0:
        raise ValueError("Negative balances require financing accounting")
    if calendar_days < 0:
        raise ValueError("Invalid accrual interval")
    if not np.isfinite(known_annual_rate):
        raise ValueError("Missing known annual rate")
    rate = max(float(known_annual_rate) - float(annual_haircut), 0.0)
    return float(investable_cash * rate * calendar_days / day_basis)


def load_treasury_coupon_rates(rate_dir: Path = RATE_DIR) -> pd.Series:
    files = sorted(Path(rate_dir).glob("tbill_*.csv"))
    if not files:
        raise FileNotFoundError("Treasury bill history is missing")
    frames = []
    for path in files:
        frame = pd.read_csv(path)
        if "13 WEEKS COUPON EQUIVALENT" not in frame.columns:
            raise ValueError(f"Unexpected Treasury columns in {path}")
        frames.append(frame[["Date", "13 WEEKS COUPON EQUIVALENT"]])
    raw = pd.concat(frames, ignore_index=True)
    raw["Date"] = pd.to_datetime(raw["Date"])
    raw["rate"] = pd.to_numeric(raw["13 WEEKS COUPON EQUIVALENT"], errors="coerce") / 100.0
    series = raw.dropna().drop_duplicates("Date").set_index("Date")["rate"].sort_index()
    if series.empty:
        raise ValueError("No usable Treasury bill rates")
    return series


def known_rate_on_sessions(rates: pd.Series, calendar: pd.DatetimeIndex) -> pd.Series:
    """Rate known at the session open is the last published rate strictly before that session."""
    known = []
    for day in calendar:
        prior = rates.loc[rates.index < pd.Timestamp(day)]
        if prior.empty:
            known.append(np.nan)
        else:
            known.append(float(prior.iloc[-1]))
    out = pd.Series(known, index=calendar, dtype=float)
    if out.isna().any():
        raise ValueError("Incomplete point-in-time cash-rate history")
    return out


def daily_cash_return(known_annual_rate: pd.Series, calendar_days: pd.Series, haircut: float = CASH_HAIRCUT) -> pd.Series:
    rate = (known_annual_rate - haircut).clip(lower=0.0)
    return rate * calendar_days / 360.0
