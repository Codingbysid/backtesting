"""Integrity-checked V12.3 scoring."""

from __future__ import annotations

from src.event_alpha_v121.validation import score_validation
from src.event_alpha_v123.provenance import PARSER_VERSION, label_compatible


def integrity_checks(manifest_ok, hashes_ok, parser_ok, duplicate_ids, prediction_manifest_ok):
    reasons = []
    if not manifest_ok:
        reasons.append("MANIFEST")
    if not hashes_ok:
        reasons.append("DOCUMENT_HASH")
    if not parser_ok:
        reasons.append("PARSER_VERSION")
    if duplicate_ids:
        reasons.append("DUPLICATE_PREDICTION_ID")
    if not prediction_manifest_ok:
        reasons.append("PREDICTION_MANIFEST")
    return {"integrity_ok": not reasons, "reasons": reasons}


def join_labels(predictions, labels, manifest_hash):
    by_id = {row["prediction_id"]: row for row in predictions}
    joined = []
    rejected = []
    for label in labels:
        prediction = by_id.get(label.get("prediction_id"))
        if prediction is None or not label_compatible(label, prediction, manifest_hash):
            rejected.append(label)
            continue
        # Human fields cannot overwrite prediction fields.
        row = dict(prediction)
        for key, value in label.items():
            if key.startswith("human_") or key in {"human_reviewer", "review_locked", "manifest_hash"}:
                row[key] = value
        joined.append(row)
    return joined, rejected


def score_population(rows, required):
    return score_validation(rows, required)


def feasibility_decision(integrity_ok, invariants_pass, accepted_total, accepted_validation, observed_repeat_opportunities, comparable_revisions, unresolved_material_examples):
    if not integrity_ok:
        return "DATA_BLOCKED"
    if not invariants_pass:
        return "PARSER_REPAIR_REQUIRED"
    if accepted_validation >= 60:
        return "HUMAN_REVIEW_REQUIRED"
    if accepted_total == 0:
        return "NO_USABLE_EXTRACTION"
    if unresolved_material_examples:
        return "TARGETED_HUMAN_ERROR_AUDIT"
    if observed_repeat_opportunities == 0:
        return "PILOT_INSUFFICIENT_FOR_REVISIONS"
    if comparable_revisions == 0:
        return "REVISION_FEASIBILITY_UNPROVEN"
    return "VALIDATION_EXPANSION_CANDIDATE"
