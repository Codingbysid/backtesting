"""Calendar frequency of funded event lots, including both partial boundary weeks."""
import pandas as pd


def weeks(calendar):
    dates = pd.DatetimeIndex(calendar)
    if dates.empty or dates.hasnans or not dates.is_unique or not dates.is_monotonic_increasing:
        raise ValueError("Expected unique ordered trading dates")
    return pd.period_range(dates[0], dates[-1], freq="W-SUN")


def in_target(entries, n_weeks):
    # Integer comparison prevents rounding a near miss into the target band.
    return n_weeks > 0 and 2 * n_weeks <= entries <= 3 * n_weeks


def compute_weekly_distribution(trades_df, calendar):
    calendar = pd.DatetimeIndex(calendar)
    idx = weeks(calendar)
    dates = pd.Series(calendar, index=calendar.to_period("W-SUN"))
    out = dates.groupby(level=0).agg(["min", "max"]).reindex(idx)
    out.columns = ["week_start", "week_end"]
    for col in out:
        out[col] = out[col].dt.strftime("%Y-%m-%d")
    out.insert(0, "week", idx.start_time.strftime("%G-W%V"))
    out["total_entries"] = 0
    if not trades_df.empty:
        entries = pd.to_datetime(trades_df["entry_date"])
        if not entries.isin(calendar).all() or trades_df.trade_id.duplicated().any():
            raise ValueError("Duplicate trade ID or entry outside evaluation calendar")
        counts = pd.crosstab(entries.dt.to_period("W-SUN"), trades_df.sleeve)
        out = out.join(counts.reindex(idx, fill_value=0))
        out["total_entries"] = out[counts.columns].sum(axis=1)
        if out.total_entries.sum() != len(entries):
            raise ValueError("Weekly counts do not reconcile to ledger")
    return out.reset_index(drop=True)
