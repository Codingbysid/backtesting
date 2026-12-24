"""Aggregate V12.1 extraction audit. No market outcomes."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.event_alpha_v121.validation import score_validation

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports" / "event_v121"
OUT = ROOT / "outputs" / "event_v121"


def _count(frame: pd.DataFrame, mask) -> int:
    if frame.empty:
        return 0
    return int(mask.sum())


def comparison_rows(predictions: pd.DataFrame, history: dict, manifest: pd.DataFrame, score: dict, parsed_documents: int = 0) -> list[dict]:
    reasons = predictions["ambiguity_reason"].fillna("") if not predictions.empty else pd.Series(dtype=str)
    rows = [
        ("Documents attempted", 120, int(len(manifest))),
        ("Verified exhibits", 86, int(manifest["status"].eq("VERIFIED_EX99_1").sum()) if not manifest.empty else 0),
        ("Parsed documents", 86, int(parsed_documents)),
        ("Guidance candidates", 281, int(len(predictions))),
        ("High-confidence predictions", 23, _count(predictions, predictions["confidence_class"].eq("HIGH_CONFIDENCE")) if not predictions.empty else 0),
        ("Ambiguous predictions", 258, _count(predictions, predictions["confidence_class"].eq("AMBIGUOUS")) if not predictions.empty else 0),
        ("Missing revenue units", 144, int(reasons.str.contains("MISSING_REVENUE_UNIT").sum()) if len(reasons) else 0),
        ("Mixed accounting basis", 68, int(reasons.str.contains("MIXED_GAAP_ADJUSTED").sum()) if len(reasons) else 0),
        ("Unresolved fiscal periods", 24, int(reasons.str.contains("UNRESOLVED_FISCAL_PERIOD").sum()) if len(reasons) else 0),
        ("Duplicate disclosures", 7, sum(1 for row in history.get("rejected", []) if row.get("reject_reason") == "DUPLICATE_DISCLOSURE")),
        ("Annual revenue guidance records", "UNMEASURED", _count(predictions, predictions["metric"].eq("REVENUE") & predictions["period_type"].eq("ANNUAL") & predictions["guidance_role"].eq("CURRENT")) if not predictions.empty else 0),
        ("Annual EPS guidance records", "UNMEASURED", _count(predictions, predictions["metric"].eq("EPS") & predictions["period_type"].eq("ANNUAL") & predictions["guidance_role"].eq("CURRENT")) if not predictions.empty else 0),
        ("Comparable revenue revisions", 0, sum(1 for row in history.get("revisions", []) if row.get("metric") == "REVENUE")),
        ("Comparable EPS revisions", 1, sum(1 for row in history.get("revisions", []) if row.get("metric") == "EPS")),
        ("Joint upward revisions", 0, 0),
        ("Unique issuers", 15, int(manifest["cik"].nunique()) if not manifest.empty else 0),
        ("Independent labels", 0, int(score.get("reviewed") or 0)),
        ("Accepted validation predictions", "UNMEASURED", int(score.get("accepted_required") or 0)),
        ("Measured precision", "UNMEASURED", "UNMEASURED" if not score.get("reviewed") else score.get("precision")),
        ("Complete-record accuracy", "UNMEASURED", "UNMEASURED" if not score.get("reviewed") else score.get("exact_accuracy")),
        ("Document-level recall", "UNMEASURED", "UNMEASURED"),
    ]
    # Joint upward revisions: same issuer, same accession, revenue UP and EPS UP.
    ups = [row for row in history.get("revisions", []) if row.get("direction") == "UP"]
    joint = 0
    rev_keys = {(row.get("issuer_id"), row.get("accession_number")) for row in ups if row.get("metric") == "REVENUE"}
    for row in ups:
        if row.get("metric") == "EPS" and (row.get("issuer_id"), row.get("accession_number")) in rev_keys:
            joint += 1
    rows[14] = ("Joint upward revisions", 0, joint)
    return [{"metric": name, "V12": v12, "V12.1": v121} for name, v12, v121 in rows]


def _metric_accuracy(rows, metric):
    scored = [
        row for row in rows
        if row.get("partition") == "validation"
        and row.get("metric") == metric
        and row.get("human_reviewer")
        and str(row.get("review_locked")).lower() in {"true", "1", "1.0"}
    ]
    if not scored:
        return "UNMEASURED"
    from src.event_alpha_v121.validation import exact_record, valid_bool

    hits = sum(int(valid_bool(row.get("human_is_valid_guidance")) is True and exact_record(row)) for row in scored)
    return hits / len(scored)


def write_reports(predictions, history, manifest, score, queue_n, zero_docs, parsed_documents=0, joined_rows=None):
    REPORT.mkdir(parents=True, exist_ok=True)
    rows = comparison_rows(predictions, history, manifest, score, parsed_documents=parsed_documents)
    pd.DataFrame(rows).to_csv(REPORT / "EXTRACTION_COMPARISON.csv", index=False)
    status = score.get("status", "HUMAN_REVIEW_REQUIRED")
    if status == "VALIDATED":
        status = "EXTRACTION_VALIDATED"
    accepted_required = int(score.get("accepted_required") or 0)
    shortfall = max(0, 60 - accepted_required)
    audit = f"""# V12.1 validation audit

Status: `{status}`

Independent human labels reviewed: {score.get('reviewed', 0)}
Accepted validation predictions in the frozen pilot: {accepted_required}
Accepted validation predictions reviewed: {score.get('accepted_reviewed', 0)}
Required accepted validation reviews: 60
Shortfall versus the V12.1 accepted-prediction safeguard: {shortfall}

Measured precision: {"UNMEASURED" if not score.get("reviewed") else score.get("precision")}
Complete-record accuracy: {"UNMEASURED" if not score.get("reviewed") else score.get("exact_accuracy")}
Precision CI95: {score.get("precision_ci95")}
Exact-accuracy CI95: {score.get("exact_ci95")}
Revenue complete-record accuracy: {_metric_accuracy(joined_rows or [], "REVENUE")}
EPS complete-record accuracy: {_metric_accuracy(joined_rows or [], "EPS")}
Document-level recall: UNMEASURED
Candidate recall: UNMEASURED
Issuer concentration is reported only after independent labels exist. Issuer-clustered observations are not treated as independent.

The original V12 minimum remains 60 independently reviewed records. V12.1 separately requires 60 reviewed accepted validation predictions before a validation claim.

Synthetic fixtures are not empirical accuracy. Candidate counts are not accuracy. Oversampled ambiguity rows are diagnostic only.

If the frozen validation partition has fewer than 60 accepted predictions, a later validation-only SEC sample is required and is not fetched here. Proposal: keep the frozen validation CIKs, add later verified EX-99.1 earnings exhibits for those issuers in accession order, keep every document from an issuer in the validation partition, and stop when 60 accepted validation predictions exist or the issuer set is exhausted. Development issuers are not used to fill the validation gate.

Review queue rows: {queue_n}
Zero-detection verified exhibits queued for recall review: {zero_docs}
"""
    (REPORT / "VALIDATION_AUDIT.md").write_text(audit)
    (REPORT / "REVIEW_INSTRUCTIONS.md").write_text(
        """# V12.1 review instructions

Launch:

```bash
python3 -m src.event_alpha_v121.run --phase review
```

Open `http://127.0.0.1:8121/item?i=0`.

Enter a reviewer identifier. Label the filing excerpt without looking up parser output. Save or lock the label. Use Uncertain when the excerpt does not support a decision. After a label is locked, add `compare=1` to the URL to see the parser prediction.

Score completed labels:

```bash
python3 -m src.event_alpha_v121.run --phase score --offline
```

Do not treat unlabeled rows as correct.

The candidate queue is `http://127.0.0.1:8121/item?i=0`.
The separate zero-detection document queue is `http://127.0.0.1:8121/recall?i=0`.
"""
    )
    decision = f"""# Event Alpha V12.1 Decision

Verdict: **{status if status in {'HUMAN_REVIEW_REQUIRED', 'INSUFFICIENT_VALIDATION_SAMPLE', 'INSUFFICIENT_ACCEPTED_PREDICTIONS', 'QUALITY_GATE_FAILED', 'EXTRACTION_VALIDATED', 'DATA_BLOCKED'} else 'HUMAN_REVIEW_REQUIRED'}**

V12.1 rebuilt structured extraction and an independent review gate. No human labels are complete, so precision, complete-record accuracy, and document-level recall are UNMEASURED.

Accepted validation predictions available in the frozen pilot: {accepted_required}.
Independent accepted validation reviews still required: {max(60, 60) if accepted_required >= 60 else 60}.
If the frozen validation partition contains fewer than 60 accepted predictions, at least {shortfall} additional accepted validation predictions must be added in a later validation-only sample before the gate can pass. That sample was not fetched.

No returns, event studies, or portfolio simulations were run. S13, S14, and S15 are not validated. V9_0 remains the reference portfolio. The historical tradable universe remains DATA_BLOCKED.

Nothing was pushed, merged, or deployed.
"""
    (REPORT / "DECISION.md").write_text(decision)
    return status
