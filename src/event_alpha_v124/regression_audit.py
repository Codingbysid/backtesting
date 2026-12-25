"""Compare V12.2 accepted annual forecasts with V12.3 outcomes. Acceptance is not ground truth."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs" / "event_v124"
V122 = ROOT / "outputs" / "event_v122" / "predictions.parquet"
V123 = ROOT / "outputs" / "event_v123" / "predictions.parquet"


def canonical_number(value):
    if value is None or pd.isna(value):
        return None
    try:
        result = Decimal(str(value))
        if not result.is_finite():
            return None
        return result.normalize()
    except (InvalidOperation, ValueError, TypeError):
        return None


def accepted_annual(df):
    return df.loc[df["classification"].eq("ACCEPTED_ANNUAL_FORECAST")].copy()


def economic_matches(previous, current):
    same_document = current.loc[
        current["accession_number"].astype(str).eq(str(previous["accession_number"]))
        & current["issuer_id"].astype(str).eq(str(previous["issuer_id"]))
        & current["metric"].eq(previous["metric"])
    ].copy()
    if same_document.empty:
        return same_document
    low = canonical_number(previous["guidance_low"])
    high = canonical_number(previous["guidance_high"])
    if low is None or high is None:
        return same_document.iloc[0:0]
    return same_document.loc[
        same_document["guidance_low"].map(canonical_number).eq(low)
        & same_document["guidance_high"].map(canonical_number).eq(high)
    ].copy()


def _text(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value).strip()


def classify_prior(previous, current_rows):
    matches = economic_matches(previous, current_rows)
    same_doc = current_rows.loc[
        current_rows["accession_number"].astype(str).eq(str(previous["accession_number"]))
        & current_rows["metric"].eq(previous["metric"])
    ]
    if matches.empty:
        if same_doc.empty:
            return "LOST_DISCOVERY", None, "no V12.3 candidate on the same accession and metric"
        reasons = " | ".join(sorted(set(same_doc.get("ambiguity_reason", pd.Series(dtype=str)).fillna("").astype(str))))
        if "UNRESOLVED_RANGE" in reasons or same_doc["guidance_low"].isna().all():
            return "LOST_NUMERIC_ASSOCIATION", same_doc.iloc[0], reasons
        return "UNRESOLVED_MATCH", same_doc.iloc[0], reasons or "numeric values differ"

    if len(matches) > 1:
        classes = set(matches["classification"].astype(str))
        if len(classes) > 1:
            return "UNRESOLVED_MATCH", matches.iloc[0], "ambiguous cross-version matches"

    row = matches.iloc[0]
    reason = _text(row.get("ambiguity_reason"))
    field_checks = [
        ("LOST_CURRENCY", _text(row.get("currency")) != _text(previous.get("currency"))),
        ("LOST_UNITS", _text(row.get("unit")) != _text(previous.get("unit"))),
        ("LOST_FISCAL_PERIOD", _text(row.get("period_end")) != _text(previous.get("period_end")) or _text(row.get("fiscal_year")) != _text(previous.get("fiscal_year"))),
        ("LOST_ACCOUNTING_BASIS", _text(row.get("accounting_basis")) != _text(previous.get("accounting_basis"))),
        ("LOST_SCOPE", _text(row.get("reporting_scope")) != _text(previous.get("reporting_scope"))),
    ]
    if row.get("classification") == "REJECTED_CONFLICT":
        return "CONFLICTING_EVIDENCE", row, reason
    if row.get("classification") == "REJECTED_DUPLICATE":
        return "LOST_DEDUPLICATION", row, reason
    for label, hit in field_checks:
        if hit and row.get("classification") != "ACCEPTED_ANNUAL_FORECAST":
            return label, row, reason
    if row.get("classification") == "ACCEPTED_ANNUAL_FORECAST":
        for label, hit in field_checks:
            if hit:
                return label, row, reason or label
        if _text(row.get("per_share_basis")) != _text(previous.get("per_share_basis")):
            return "UNRESOLVED_MATCH", row, "per-share basis differs"
        prior_loc = _text(previous.get("source_locator"))
        current_loc = _text(row.get("source_locator"))
        status = "RETAINED" if prior_loc and prior_loc == current_loc else "RECOVERED_DIFFERENT_LOCATION"
        return status, row, ""
    checks = [
        ("LOST_CURRENCY", "CURRENCY" in reason or _text(row.get("currency")) in {"", "UNRESOLVED"}),
        ("LOST_UNITS", "UNIT" in reason),
        ("LOST_FISCAL_PERIOD", "FISCAL" in reason or _text(row.get("period_end")) in {"", "None", "nan"}),
        ("LOST_ACCOUNTING_BASIS", "ACCOUNTING" in reason or "BASIS" in reason),
        ("LOST_SCOPE", "SCOPE" in reason or _text(row.get("reporting_scope")) not in {"", "TOTAL_COMPANY"}),
        ("LOST_NUMERIC_ASSOCIATION", "RANGE" in reason),
    ]
    for label, hit in checks:
        if hit:
            return label, row, reason
    return "UNRESOLVED_MATCH", row, reason or _text(row.get("classification"))


def run_audit():
    OUT.mkdir(parents=True, exist_ok=True)
    if not V122.is_file() or not V123.is_file():
        return {"status": "DATA_BLOCKED", "missing": [str(p) for p in (V122, V123) if not p.is_file()]}
    previous = accepted_annual(pd.read_parquet(V122))
    current = pd.read_parquet(V123)
    rows = []
    for item in previous.to_dict(orient="records"):
        status, match, reasons = classify_prior(item, current)
        rows.append({
            "issuer": item.get("issuer_id"),
            "ticker": item.get("ticker"),
            "accession": item.get("accession_number"),
            "metric": item.get("metric"),
            "partition": item.get("partition"),
            "prior_acceptance": item.get("classification"),
            "prior_low": item.get("guidance_low"),
            "prior_high": item.get("guidance_high"),
            "prior_period_end": item.get("period_end"),
            "prior_currency": item.get("currency"),
            "prior_basis": item.get("accounting_basis"),
            "prior_share": item.get("per_share_basis"),
            "prior_scope": item.get("reporting_scope"),
            "current_classification": None if match is None else match.get("classification"),
            "current_failure_reasons": reasons,
            "economic_match_status": status,
            "evidence_locator": item.get("source_locator") if match is None else match.get("source_locator"),
            "prior_locator": item.get("source_locator"),
            "source_document_hash": item.get("document_sha256"),
            "acceptance_timestamp": item.get("acceptance_timestamp"),
            "cik": item.get("cik"),
        })
    frame = pd.DataFrame(rows)
    frame.to_csv(OUT / "regression_audit.csv", index=False)
    return {"status": "AUDITED", "prior_accepted": int(len(frame)), "statuses": frame["economic_match_status"].value_counts().to_dict() if not frame.empty else {}}
