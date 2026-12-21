"""Frozen cross-sectional ranking & point-in-time snapshot selector (no lookahead)."""

from __future__ import annotations

import numpy as np
import pandas as pd


def industry_standardize(
    frame: pd.DataFrame,
    feature: str,
    industry_column: str = "industry",
    minimum_peers: int = 10,
) -> pd.Series:
    """Frozen 2.5%/97.5% winsorized industry z-score with strict minimum_peers guard."""
    result = pd.Series(np.nan, index=frame.index, dtype=float)
    if frame.empty or feature not in frame.columns:
        return result
    for _, group in frame.groupby(industry_column):
        values = group[feature].replace([np.inf, -np.inf], np.nan).dropna()
        if len(values) < minimum_peers:
            continue
        low = values.quantile(0.025)
        high = values.quantile(0.975)
        clipped = values.clip(lower=low, upper=high)
        sd = clipped.std(ddof=1)
        if not np.isfinite(sd) or sd <= 1e-12:
            continue
        result.loc[values.index] = (clipped - clipped.mean()) / sd
    return result


def industry_percentile(
    frame: pd.DataFrame,
    score_column: str,
    industry_column: str = "industry",
    minimum_peers: int = 10,
) -> pd.Series:
    """Frozen average-tie industry percentile rank with strict minimum_peers guard."""
    if frame.empty or score_column not in frame.columns:
        return pd.Series(np.nan, index=frame.index, dtype=float)
    grouped = frame.groupby(industry_column)[score_column]
    ranks = grouped.rank(method="average", pct=True)
    counts = grouped.transform("count")
    return ranks.where(counts >= minimum_peers)


def latest_cross_section_at(
    snapshots: pd.DataFrame,
    decision_date: pd.Timestamp,
    max_statement_age_days: int = 180,
    known_at_cutoff: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """Return latest known financial snapshot per issuer as of decision_date (strictly causal).

    Filters out stale statements whose `(decision_date - period_end).days > max_statement_age_days`.
    Never uses future peer filings and never imputes missing values.
    """
    dec = pd.Timestamp(decision_date).normalize()
    sub = snapshots.loc[pd.to_datetime(snapshots["decision_date"]).le(dec)]
    if known_at_cutoff is not None:
        cutoff = pd.Timestamp(known_at_cutoff)
        cutoff = cutoff.tz_localize("UTC") if cutoff.tzinfo is None else cutoff.tz_convert("UTC")
        sub = sub.loc[pd.to_datetime(sub["known_at"], utc=True).le(cutoff)]
    if sub.empty:
        return sub
    # Latest available disclosure per issuer (ties broken by accession_number)
    latest = (
        sub.sort_values(["issuer_id", "known_at", "accession_number"])
        .drop_duplicates(["issuer_id"], keep="last")
        .copy()
    )
    age = (dec - pd.to_datetime(latest["period_end"])).dt.days
    latest = latest.loc[age.le(max_statement_age_days) & age.ge(0)].copy()
    return latest
