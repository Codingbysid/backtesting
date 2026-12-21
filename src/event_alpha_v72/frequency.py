"""Ledger-derived funded equity-event frequency."""

from __future__ import annotations

import pandas as pd


def funded_equity_frequency(ledger, calendar, tolerance=1e-8):
    required = {"event_id", "asset_type", "execution_date", "applied_notional", "is_new_event"}
    missing = required - set(ledger.columns)
    if missing:
        raise ValueError(f"Missing columns: {missing}")
    calendar = pd.DatetimeIndex(calendar).normalize()
    weeks = pd.period_range(calendar.min(), calendar.max(), freq="W-SUN")
    events = ledger.loc[
        ledger["asset_type"].eq("equity")
        & ledger["is_new_event"].eq(True)
        & ledger["applied_notional"].gt(tolerance)
    ].copy()
    if events.empty:
        counts = pd.Series(0, index=weeks, dtype=int)
        return {
            "funded_entries": 0,
            "weeks": int(len(counts)),
            "entries_per_week": 0.0,
            "zero_week_share": 1.0,
            "one_two_week_share": 0.0,
            "longest_drought": int(len(counts)),
            "weekly_distribution": counts,
        }
    if events["event_id"].isna().any():
        raise ValueError("Missing event identifiers")
    events["execution_date"] = pd.to_datetime(events["execution_date"]).dt.normalize()
    if not events["execution_date"].isin(calendar).all():
        raise ValueError("Off-calendar execution")
    events = events.sort_values("execution_date").drop_duplicates("event_id", keep="first")
    events["week"] = events["execution_date"].dt.to_period("W-SUN")
    counts = events.groupby("week").size().reindex(weeks, fill_value=0)
    drought = 0
    current = 0
    for count in counts:
        current = current + 1 if count == 0 else 0
        drought = max(drought, current)
    return {
        "funded_entries": int(counts.sum()),
        "weeks": int(len(counts)),
        "entries_per_week": float(counts.mean()),
        "zero_week_share": float(counts.eq(0).mean()),
        "one_two_week_share": float(counts.between(1, 2).mean()),
        "longest_drought": int(drought),
        "weekly_distribution": counts,
    }


def equity_event_ledger_from_lots(lots: pd.DataFrame, applied_notional: pd.Series | None = None) -> pd.DataFrame:
    frame = lots.copy()
    frame["event_id"] = frame["trade_id"].astype(str)
    frame["asset_type"] = "equity"
    frame["execution_date"] = pd.to_datetime(frame["entry"] if "entry" in frame.columns else frame["entry_date"])
    if applied_notional is None:
        if "entry_weight" in frame.columns:
            frame["applied_notional"] = frame["entry_weight"].astype(float)
        elif "weight" in frame.columns:
            frame["applied_notional"] = frame["weight"].astype(float)
        else:
            raise ValueError("Lot ledger has no applied weight")
    else:
        frame["applied_notional"] = applied_notional.reindex(frame["event_id"]).to_numpy()
    frame["is_new_event"] = True
    return frame[["event_id", "asset_type", "execution_date", "applied_notional", "is_new_event", "ticker"]].copy()
