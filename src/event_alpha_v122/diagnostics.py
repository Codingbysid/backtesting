"""Forensic diagnostics for frozen V12.1 predictions. Not independent truth."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs" / "event_v122"
PRED = ROOT / "outputs" / "event_v121" / "predictions.parquet"

FORWARD = (
    r"guidance|outlook|forecast|expects?|expected|anticipat|project|"
    r"reaffirm|reiterat|raises?|withdraw"
)
HISTORICAL = (
    r"balance sheets?|statements? of (?:operations|income|cash flows)|"
    r"three months ended|six months ended|nine months ended|twelve months ended|"
    r"actual results|reported results"
)


def audit_predictions(df: pd.DataFrame) -> dict:
    df = df.copy()
    locator = df["source_locator"].fillna("").astype(str)
    df["source_type"] = "OTHER"
    df.loc[locator.str.startswith("table:"), "source_type"] = "TABLE"
    df.loc[locator.str.match(r"^p:"), "source_type"] = "PARAGRAPH"

    groupings = {
        "confidence": ["confidence_class"],
        "source": ["source_type"],
        "metric": ["metric"],
        "role": ["guidance_role"],
        "document": ["accession_number"],
        "issuer": ["issuer_id"],
        "source_role": ["source_type", "guidance_role"],
        "fiscal": ["period_type"],
    }
    for name, cols in groupings.items():
        if all(c in df.columns for c in cols):
            (
                df.groupby(cols, dropna=False)
                .size()
                .reset_index(name="count")
                .sort_values("count", ascending=False)
                .to_csv(OUT / f"baseline_{name}.csv", index=False)
            )

    if "ambiguity_reason" in df:
        reasons = df["ambiguity_reason"].fillna("").str.split("|", regex=False).explode()
        reasons = reasons[reasons.ne("")]
        reasons.value_counts().rename_axis("reason").reset_index(name="count").to_csv(
            OUT / "baseline_ambiguity.csv", index=False
        )

    economic_key = [
        "issuer_id",
        "accession_number",
        "metric",
        "period_end",
        "accounting_basis",
        "guidance_low",
        "guidance_high",
    ]
    duplicate_rows = 0
    if all(c in df.columns for c in economic_key):
        complete = df.dropna(subset=["guidance_low", "guidance_high"])
        duplicates = complete.duplicated(economic_key, keep=False)
        duplicate_rows = int(duplicates.sum())
        complete.loc[duplicates].to_csv(OUT / "baseline_possible_duplicates.csv", index=False)

    excerpt = df.get("source_excerpt", pd.Series("", index=df.index)).fillna("").astype(str)
    heading = (
        df.get("column_heading", pd.Series("", index=df.index)).fillna("").astype(str)
        + " "
        + df.get("row_label", pd.Series("", index=df.index)).fillna("").astype(str)
        + " "
        + df.get("table_caption", pd.Series("", index=df.index)).fillna("").astype(str)
    )
    blob = excerpt + " " + heading
    no_range = df["guidance_low"].isna() | df["guidance_high"].isna()
    no_forward = ~blob.str.contains(FORWARD, case=False, regex=True)
    historical = blob.str.contains(HISTORICAL, case=False, regex=True)
    unresolved = df["ambiguity_reason"].fillna("").str.contains("UNRESOLVED_FISCAL_PERIOD")
    plausible = (
        df["metric"].isin(["REVENUE", "EPS"])
        & df["guidance_low"].notna()
        & df["guidance_high"].notna()
        & ~no_forward
    )
    per_doc = df.groupby("accession_number").size()
    table_id = locator.str.extract(r"^(table:\d+)", expand=False)
    per_table = df.loc[table_id.notna()].assign(table_id=table_id).groupby(["accession_number", "table_id"]).size()

    summary = {
        "total": int(len(df)),
        "unique_documents": int(df["accession_number"].nunique()),
        "mean_candidates_per_document": float(len(df) / max(1, df["accession_number"].nunique())),
        "confidence_counts": df["confidence_class"].fillna("MISSING").value_counts().to_dict(),
        "table_candidates": int((df["source_type"] == "TABLE").sum()),
        "paragraph_candidates": int((df["source_type"] == "PARAGRAPH").sum()),
        "table_share": float((df["source_type"] == "TABLE").mean()) if len(df) else 0.0,
        "inferred_historical_context": int(historical.sum()),
        "inferred_no_forward_evidence": int(no_forward.sum()),
        "missing_numeric_range": int(no_range.sum()),
        "duplicate_numeric_assignments": duplicate_rows,
        "reconciliation_only": int(df["confidence_class"].eq("RECONCILIATION_ONLY").sum()),
        "unresolved_fiscal": int(unresolved.sum()),
        "unresolved_fiscal_in_plausible_guidance": int((unresolved & plausible).sum()),
        "max_candidates_in_one_document": int(per_doc.max()) if len(per_doc) else 0,
        "documents_with_over_100_candidates": int((per_doc > 100).sum()),
        "max_candidates_in_one_table": int(per_table.max()) if len(per_table) else 0,
        "classification_note": "Historical, forward-evidence, and duplicate counts are inferred from stored fields, not independently verified.",
    }
    top_docs = (
        per_doc.sort_values(ascending=False)
        .head(10)
        .rename("count")
        .reset_index()
    )
    top_docs.to_csv(OUT / "baseline_top_documents.csv", index=False)
    return summary


def run_diagnostics() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    if not PRED.is_file():
        return {"status": "DATA_BLOCKED", "reason": "V121_PREDICTIONS_MISSING"}
    df = pd.read_parquet(PRED)
    overall = audit_predictions(df)
    development = df.loc[df["partition"].eq("development")] if "partition" in df else df.iloc[0:0]
    validation = df.loc[df["partition"].eq("validation")] if "partition" in df else df.iloc[0:0]
    # Development examples may be inspected. Validation remains aggregate-only.
    dev_summary = {
        "n": int(len(development)),
        "table_share": float(development["source_locator"].astype(str).str.startswith("table:").mean()) if len(development) else 0.0,
        "confidence": development["confidence_class"].value_counts().to_dict() if len(development) else {},
    }
    if len(development):
        development.groupby(["guidance_role", "metric"], dropna=False).size().reset_index(name="count").to_csv(
            OUT / "development_role_metric.csv", index=False
        )
    val_summary = {
        "n": int(len(validation)),
        "documents": int(validation["accession_number"].nunique()) if len(validation) else 0,
        "confidence": validation["confidence_class"].value_counts().to_dict() if len(validation) else {},
        "table_share": float(validation["source_locator"].astype(str).str.startswith("table:").mean()) if len(validation) else 0.0,
    }
    payload = {
        "status": "DIAGNOSED",
        "overall": overall,
        "development": dev_summary,
        "validation_aggregate": val_summary,
    }
    (OUT / "diagnose_summary.json").write_text(json.dumps(payload, indent=2, default=str))
    return payload
