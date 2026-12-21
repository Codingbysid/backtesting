"""Point-in-time membership helpers. Current constituents are not treated as historical membership."""

from __future__ import annotations

import pandas as pd


def historical_members(membership: pd.DataFrame, asof_timestamp) -> set:
    t = pd.Timestamp(asof_timestamp)
    m = membership.copy()
    effective = m["effective_from"].le(t) & (m["effective_to"].isna() | m["effective_to"].gt(t))
    known = m["source_publication_timestamp"].notna() & m["source_publication_timestamp"].le(t)
    return set(m.loc[effective & known, "security_id"])


def date_added_eligible(ticker: str, asof, added_map: dict) -> bool:
    added = added_map.get(ticker)
    if added is None or pd.isna(added):
        return True
    return pd.Timestamp(asof) >= pd.Timestamp(added)
