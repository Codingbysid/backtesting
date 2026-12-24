"""V12.2 validation gates. Thresholds are unchanged."""

from __future__ import annotations

import math

from src.event_alpha_v121.validation import MIN_ACCEPTED_REVIEWED, MIN_EXACT, MIN_PRECISION, MIN_REVIEWED, score_validation
from src.event_alpha_v122.provenance import MANIFEST_HASH, PARSER_VERSION, label_compatible


def compatible_rows(labels, predictions, manifest_hash=MANIFEST_HASH):
    by_pred = {row["prediction_id"]: row for row in predictions}
    accepted = []
    rejected = []
    for label in labels:
        prediction = by_pred.get(label.get("prediction_id"))
        if prediction is None or not label_compatible(label, prediction, manifest_hash):
            rejected.append(label)
            continue
        if prediction.get("parser_version") != PARSER_VERSION:
            rejected.append(label)
            continue
        accepted.append({**prediction, **label})
    return accepted, rejected


def expansion_estimate(accepted, verified_documents, target=60):
    if verified_documents <= 0:
        return {"status": "NO_DOCUMENTS", "estimated_documents": None}
    rate = accepted / verified_documents
    if accepted == 0:
        return {"status": "RATE_UNIDENTIFIED", "estimated_documents": None}
    return {"status": "ROUGH_PLANNING_ESTIMATE", "accepted_per_exhibit": rate, "estimated_documents": math.ceil(target / rate)}


def decide(integrity_ok, accepted_validation, reviewed, score_status):
    if not integrity_ok:
        return "DATA_BLOCKED"
    if accepted_validation == 0:
        return "INSUFFICIENT_ACCEPTED_PREDICTIONS"
    if accepted_validation < 60:
        return "INSUFFICIENT_VALIDATION_SAMPLE"
    if reviewed < MIN_REVIEWED or score_status == "HUMAN_REVIEW_REQUIRED":
        return "HUMAN_REVIEW_REQUIRED"
    if score_status == "QUALITY_GATE_FAILED":
        return "QUALITY_GATE_FAILED"
    if score_status == "VALIDATED" and accepted_validation >= MIN_ACCEPTED_REVIEWED:
        return "EXTRACTION_VALIDATED"
    return "HUMAN_REVIEW_REQUIRED"
