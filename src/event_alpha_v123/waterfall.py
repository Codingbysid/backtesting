"""Extraction waterfall over stored predictions."""

from __future__ import annotations

import pandas as pd


def waterfall(df, stages):
    active = pd.Series(True, index=df.index)
    records = []
    for stage, column in stages:
        valid = df[column].fillna(False).astype(bool)
        before = int(active.sum())
        lost = int((active & ~valid).sum())
        active &= valid
        records.append({
            "stage": stage,
            "input": before,
            "lost_at_stage": lost,
            "remaining": int(active.sum()),
            "independent_failures": int((~valid).sum()),
            "retention": (float(active.sum() / before) if before else None),
        })
    return pd.DataFrame(records)


def annotate_v122(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    reason = out.get("ambiguity_reason", pd.Series("", index=out.index)).fillna("").astype(str)
    out["stage_verified"] = True
    out["stage_prospective"] = out.get("admission_reason", pd.Series("", index=out.index)).fillna("").ne("NO_FORWARD_EVIDENCE")
    out["stage_annual"] = out.get("period_type", pd.Series("", index=out.index)).fillna("").eq("ANNUAL") | out.get("fiscal_status", pd.Series("", index=out.index)).fillna("").eq("ANNUAL_FY_IDENTIFIED_DATE_UNRESOLVED")
    out["stage_metric"] = out.get("metric", pd.Series("", index=out.index)).isin(["REVENUE", "EPS"])
    out["stage_numeric_assoc"] = ~reason.str.contains("UNRESOLVED_RANGE")
    out["stage_range"] = out.get("guidance_low").notna() & out.get("guidance_high").notna()
    out["stage_currency"] = out.get("currency", pd.Series("", index=out.index)).fillna("").isin(["USD", "CAD", "EUR", "GBP"])
    out["stage_units"] = ~reason.str.contains("MISSING_REVENUE_UNIT|CONFLICTING_UNITS")
    out["stage_period"] = out.get("fiscal_status", pd.Series("", index=out.index)).fillna("").eq("RESOLVED")
    out["stage_basis"] = ~reason.str.contains("UNKNOWN_ACCOUNTING_BASIS|PER_SHARE_BASIS_UNRESOLVED")
    out["stage_scope"] = out.get("reporting_scope", pd.Series("", index=out.index)).fillna("").eq("TOTAL_COMPANY")
    out["stage_accepted"] = out.get("classification", pd.Series("", index=out.index)).eq("ACCEPTED_ANNUAL_FORECAST")
    out["stage_comparable"] = False
    out["stage_revision"] = False
    return out


STAGES = [
    ("verified_candidate", "stage_verified"),
    ("prospective", "stage_prospective"),
    ("annual", "stage_annual"),
    ("metric", "stage_metric"),
    ("numeric_association", "stage_numeric_assoc"),
    ("range_or_point", "stage_range"),
    ("currency", "stage_currency"),
    ("units", "stage_units"),
    ("annual_period", "stage_period"),
    ("accounting_basis", "stage_basis"),
    ("reporting_scope", "stage_scope"),
    ("accepted", "stage_accepted"),
    ("comparable_prior", "stage_comparable"),
    ("revision", "stage_revision"),
]
