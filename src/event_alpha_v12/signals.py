"""Predeclared V12 guidance-revision signal generators (S13, S14, S15)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha_v10.filing_timestamps import build_xnys_calendar, map_filing_availability


def _attach_pit_dates(df: pd.DataFrame, calendar: pd.DatetimeIndex) -> pd.DataFrame:
    if df.empty:
        return df.copy()
    out = df.copy()
    dec_list, exec_list, exec_ts_list = [], [], []
    for k in out["known_at"]:
        m = map_filing_availability(pd.Timestamp(k), calendar)
        dec_list.append(m["decision_date"])
        exec_list.append(m["execution_date"])
        exec_ts_list.append(m["execution_timestamp_utc"])
    out["decision_date"] = pd.to_datetime(dec_list)
    out["execution_date"] = pd.to_datetime(exec_list)
    out["execution_timestamp_utc"] = pd.to_datetime(exec_ts_list, utc=True)
    # Strict causal check: known_at strictly before execution_timestamp_utc
    valid = out["execution_timestamp_utc"].notna() & (pd.to_datetime(out["known_at"], utc=True) < out["execution_timestamp_utc"])
    return out.loc[valid].copy()


def _enforce_one_active_per_issuer(events: pd.DataFrame, hold_sessions: int, calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """Keep at most one active position per issuer per sleeve (non-overlapping)."""
    if events.empty:
        return events.copy()
    cal_pos = {pd.Timestamp(d).normalize(): i for i, d in enumerate(calendar)}
    ev = events.sort_values(["execution_date", "issuer_id"]).copy()
    keep_idx: list[int] = []
    busy_until: dict[str, int] = {}
    for idx, row in ev.iterrows():
        ed = pd.Timestamp(row["execution_date"]).normalize()
        p = cal_pos.get(ed)
        if p is None:
            continue
        iss = str(row["issuer_id"])
        if iss in busy_until and p < busy_until[iss]:
            continue
        busy_until[iss] = p + hold_sessions
        keep_idx.append(idx)
    return ev.loc[keep_idx].reset_index(drop=True)


def build_v12_signals(
    revisions: pd.DataFrame,
    closes: pd.DataFrame | None = None,
    calendar: pd.DatetimeIndex | None = None,
    hold_sessions: int = 40,
) -> dict[str, pd.DataFrame]:
    """Generate S13 (rev up), S14 (EPS up, GAAP/adj separate), and S15 (joint up) events.

    No magnitude thresholds, no ML, no price-confirmation filters.
    """
    cols = [
        "sleeve", "issuer_id", "ticker", "accession_number", "known_at",
        "decision_date", "execution_date", "execution_timestamp_utc",
        "period_end", "accounting_basis", "signal_score", "hold_sessions",
    ]
    if revisions.empty:
        empty = pd.DataFrame(columns=cols)
        return {"S13": empty.copy(), "S14": empty.copy(), "S15": empty.copy()}

    cal = calendar if calendar is not None else build_xnys_calendar()
    rev = revisions.copy()
    rev = rev.loc[
        (rev["period_type"].astype(str).str.upper() == "ANNUAL")
        & (rev["revision_direction"].astype(str).str.upper() == "UP")
    ].copy()
    rev = _attach_pit_dates(rev, cal)
    if rev.empty:
        empty = pd.DataFrame(columns=cols)
        return {"S13": empty.copy(), "S14": empty.copy(), "S15": empty.copy()}

    # S13: Annual revenue midpoint increase
    s13 = rev.loc[rev["metric"].astype(str).str.upper() == "REVENUE"].copy()
    if not s13.empty:
        s13["sleeve"] = "S13"
        s13["signal_score"] = pd.to_numeric(s13["revision_relative"], errors="coerce")
        s13["hold_sessions"] = int(hold_sessions)
        s13 = _enforce_one_active_per_issuer(s13, hold_sessions, cal)
        s13 = s13[cols].copy()
    else:
        s13 = pd.DataFrame(columns=cols)

    # S14: Annual diluted EPS midpoint increase (GAAP and adjusted kept strictly separate)
    s14 = rev.loc[
        (rev["metric"].astype(str).str.upper() == "EPS")
        & (rev["accounting_basis"].astype(str).str.upper().isin({"GAAP", "ADJUSTED"}))
    ].copy()
    if not s14.empty:
        scores = []
        for _, row in s14.iterrows():
            delta = float(row["revision_absolute"]) if pd.notna(row["revision_absolute"]) else np.nan
            price = np.nan
            if closes is not None and not closes.empty:
                tk = str(row["ticker"])
                dd = pd.Timestamp(row["decision_date"]).normalize()
                if tk in closes.columns:
                    avail = closes.loc[closes.index <= dd, tk].dropna()
                    if not avail.empty:
                        price = float(avail.iloc[-1])
            scores.append(delta / price if (np.isfinite(delta) and np.isfinite(price) and price > 0) else np.nan)
        s14["sleeve"] = "S14"
        s14["signal_score"] = scores
        s14["hold_sessions"] = int(hold_sessions)
        s14 = _enforce_one_active_per_issuer(s14, hold_sessions, cal)
        s14 = s14[cols].copy()
    else:
        s14 = pd.DataFrame(columns=cols)

    # S15: Joint revenue AND comparable EPS guidance raised in SAME accession & fiscal year
    if not s13.empty and not s14.empty:
        rev_all = rev.loc[rev["metric"].astype(str).str.upper() == "REVENUE"]
        eps_all = rev.loc[
            (rev["metric"].astype(str).str.upper() == "EPS")
            & (rev["accounting_basis"].astype(str).str.upper().isin({"GAAP", "ADJUSTED"}))
        ]
        merged = rev_all.merge(
            eps_all[["issuer_id", "accession_number", "period_end", "accounting_basis", "revision_absolute"]],
            on=["issuer_id", "accession_number", "period_end"],
            suffixes=("_rev", "_eps"),
        )
        if not merged.empty:
            merged["sleeve"] = "S15"
            merged["accounting_basis"] = merged["accounting_basis_eps"]
            merged["signal_score"] = pd.to_numeric(merged["revision_relative"], errors="coerce")
            merged["hold_sessions"] = int(hold_sessions)
            merged = merged.drop_duplicates(subset=["issuer_id", "accession_number", "period_end"])
            merged = _enforce_one_active_per_issuer(merged, hold_sessions, cal)
            s15 = merged[cols].copy()
        else:
            s15 = pd.DataFrame(columns=cols)
    else:
        s15 = pd.DataFrame(columns=cols)

    return {"S13": s13, "S14": s14, "S15": s15}
