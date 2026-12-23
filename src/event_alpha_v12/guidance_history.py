"""Point-in-time guidance revision alignment engine."""

from __future__ import annotations

import numpy as np
import pandas as pd

MATCH_KEYS = [
    "issuer_id",
    "metric",
    "period_end",
    "period_type",
    "accounting_basis",
    "currency",
    "reporting_scope",
]

ACCEPTED_CONFIDENCE = frozenset({"VERIFIED", "HIGH_CONFIDENCE"})
WITHDRAW_ACTIONS = frozenset({"WITHDRAWN", "SUSPENDED", "RESCINDED"})


def guidance_midpoint(low: float, high: float) -> float:
    if not np.isfinite(low):
        return np.nan
    if not np.isfinite(high):
        return np.nan
    if low > high:
        return np.nan
    return 0.5 * (low + high)


def prepare_guidance_for_history(
    frame: pd.DataFrame,
    allow_high_confidence: bool = True,
    split_factors: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Filter, deduplicate within accession, and optionally split-adjust EPS before revision matching.

    Returns (clean_frame, rejected_frame_with_reasons).
    """
    if frame.empty:
        return frame.copy(), pd.DataFrame(columns=["accession_number", "issuer_id", "metric", "reject_reason"])

    data = frame.copy()
    if "reporting_scope" not in data.columns:
        data["reporting_scope"] = "TOTAL_COMPANY"

    rejected_rows: list[dict] = []
    allowed = ACCEPTED_CONFIDENCE if allow_high_confidence else frozenset({"VERIFIED"})

    keep_mask = pd.Series(True, index=data.index)
    for idx, row in data.iterrows():
        conf = str(row.get("confidence_class", "")).upper()
        if conf not in allowed:
            keep_mask.loc[idx] = False
            rejected_rows.append({
                "accession_number": row.get("accession_number"),
                "issuer_id": row.get("issuer_id"),
                "metric": row.get("metric"),
                "reject_reason": f"CONFIDENCE_{conf or 'MISSING'}",
            })
            continue
        action = str(row.get("guidance_action", "")).upper()
        if action == "ACTUAL":
            keep_mask.loc[idx] = False
            rejected_rows.append({
                "accession_number": row.get("accession_number"),
                "issuer_id": row.get("issuer_id"),
                "metric": row.get("metric"),
                "reject_reason": "HISTORICAL_ACTUAL",
            })
            continue
        missing_key = any(pd.isna(row.get(k)) or str(row.get(k)).strip() in {"", "None", "UNKNOWN"} for k in ("issuer_id", "metric", "period_end", "period_type", "currency"))
        if str(row.get("metric", "")).upper() == "EPS" and str(row.get("accounting_basis", "")).upper() not in {"GAAP", "ADJUSTED"}:
            missing_key = True
        if missing_key:
            keep_mask.loc[idx] = False
            rejected_rows.append({
                "accession_number": row.get("accession_number"),
                "issuer_id": row.get("issuer_id"),
                "metric": row.get("metric"),
                "reject_reason": "MISSING_ECONOMIC_KEY",
            })
            continue
        if str(row.get("currency", "")).upper() == "UNKNOWN":
            keep_mask.loc[idx] = False
            rejected_rows.append({
                "accession_number": row.get("accession_number"),
                "issuer_id": row.get("issuer_id"),
                "metric": row.get("metric"),
                "reject_reason": "UNKNOWN_CURRENCY",
            })
            continue

    clean = data.loc[keep_mask].copy()
    if clean.empty:
        return clean, pd.DataFrame(rejected_rows)

    # Apply optional causal cumulative split factor for EPS comparisons (split_factor = shares_new / shares_old).
    if split_factors is not None and not split_factors.empty and "metric" in clean.columns:
        # Expect columns: issuer_id, effective_date, split_factor
        sf = split_factors.copy()
        sf["effective_date"] = pd.to_datetime(sf["effective_date"], utc=True)
        sf = sf.sort_values(["issuer_id", "effective_date"])
        clean["known_at_dt"] = pd.to_datetime(clean["known_at"], utc=True)
        for iss, grp in sf.groupby("issuer_id"):
            iss_mask = (clean["issuer_id"] == iss) & (clean["metric"] == "EPS")
            if not iss_mask.any():
                continue
            for _, srow in grp.iterrows():
                adj_mask = iss_mask & (clean["known_at_dt"] < srow["effective_date"])
                factor = float(srow["split_factor"])
                if factor > 0 and adj_mask.any():
                    clean.loc[adj_mask, "guidance_low"] = pd.to_numeric(clean.loc[adj_mask, "guidance_low"], errors="coerce") / factor
                    clean.loc[adj_mask, "guidance_high"] = pd.to_numeric(clean.loc[adj_mask, "guidance_high"], errors="coerce") / factor
                    if "guidance_midpoint" in clean.columns:
                        clean.loc[adj_mask, "guidance_midpoint"] = pd.to_numeric(clean.loc[adj_mask, "guidance_midpoint"], errors="coerce") / factor
        clean = clean.drop(columns=["known_at_dt"])

    # Deterministic deduplication within same accession number & economic key.
    # Prefer VERIFIED over HIGH_CONFIDENCE, then WITHDRAWN/RAISED/LOWERED/REAFFIRMED, then lowest block_id.
    conf_rank = {"VERIFIED": 0, "HIGH_CONFIDENCE": 1}
    clean["_cr"] = clean["confidence_class"].astype(str).str.upper().map(conf_rank).fillna(9)
    clean["_bid"] = pd.to_numeric(clean.get("block_id", 0), errors="coerce").fillna(0)
    clean["known_at"] = pd.to_datetime(clean["known_at"], utc=True, errors="raise")
    clean["period_end"] = pd.to_datetime(clean["period_end"], errors="raise")

    dedup_keys = MATCH_KEYS + ["accession_number"]
    before_n = len(clean)
    clean = clean.sort_values(dedup_keys + ["_cr", "known_at", "_bid"])
    dups = clean.loc[clean.duplicated(subset=dedup_keys, keep="first")]
    for _, row in dups.iterrows():
        rejected_rows.append({
            "accession_number": row.get("accession_number"),
            "issuer_id": row.get("issuer_id"),
            "metric": row.get("metric"),
            "reject_reason": "SAME_ACCESSION_DUPLICATE",
        })
    clean = clean.drop_duplicates(subset=dedup_keys, keep="first").drop(columns=["_cr", "_bid"])
    _ = before_n
    return clean, pd.DataFrame(rejected_rows)


def build_revision_history(frame: pd.DataFrame) -> pd.DataFrame:
    """Reference point-in-time revision builder (matches strictly equivalent guidance keys)."""
    keys = list(MATCH_KEYS)
    required = keys + [
        "known_at",
        "accession_number",
        "guidance_low",
        "guidance_high",
        "guidance_action",
    ]
    missing = set(required) - set(frame.columns)
    if missing:
        raise ValueError(f"Missing guidance columns: {missing}")
    if frame.empty:
        return pd.DataFrame()

    data = frame.copy()
    data["known_at"] = pd.to_datetime(data["known_at"], utc=True, errors="raise")
    data["period_end"] = pd.to_datetime(data["period_end"], errors="raise")
    data = data.sort_values(keys + ["known_at", "accession_number"])

    output: list[dict] = []
    for _, group in data.groupby(keys, dropna=False, sort=False):
        previous = None
        for _, row in group.iterrows():
            action = str(row["guidance_action"]).upper()
            if action in WITHDRAW_ACTIONS:
                previous = None
                continue

            low = float(row["guidance_low"]) if pd.notna(row["guidance_low"]) else np.nan
            high = float(row["guidance_high"]) if pd.notna(row["guidance_high"]) else np.nan
            midpoint = guidance_midpoint(low, high)
            if not np.isfinite(midpoint):
                continue

            if previous is not None:
                prior_time = previous["known_at"]
                if prior_time >= row["known_at"]:
                    continue

                old_mid = previous["midpoint"]
                revision_absolute = midpoint - old_mid
                revision_relative = (
                    revision_absolute / abs(old_mid) if abs(old_mid) > 1e-8 else np.nan
                )
                old_width = previous["high"] - previous["low"]
                new_width = high - low

                output.append({
                    **row.to_dict(),
                    "prior_known_at": prior_time,
                    "prior_accession": previous["accession"],
                    "prior_midpoint": old_mid,
                    "current_midpoint": midpoint,
                    "revision_absolute": revision_absolute,
                    "revision_relative": revision_relative,
                    "range_width_change": new_width - old_width,
                    "revision_direction": (
                        "UP" if revision_absolute > 0
                        else "DOWN" if revision_absolute < 0
                        else "UNCHANGED"
                    ),
                })

            previous = {
                "known_at": row["known_at"],
                "accession": row["accession_number"],
                "midpoint": midpoint,
                "low": low,
                "high": high,
            }

    return pd.DataFrame(output)
