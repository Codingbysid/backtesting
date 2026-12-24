"""Conservative V12.1 extraction validation."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from math import sqrt

import pandas as pd

MIN_REVIEWED = 60
MIN_ACCEPTED_REVIEWED = 60
MIN_PRECISION = 0.95
MIN_EXACT = 0.90

TEXT_FIELDS = (
    "metric",
    "accounting_basis",
    "period_type",
    "fiscal_year",
    "period_end",
    "currency",
    "reporting_scope",
    "per_share_basis",
    "metric_definition",
    "guidance_role",
    "unit",
)

NUMERIC_FIELDS = (
    "guidance_low",
    "guidance_high",
    "guidance_midpoint",
)


def clean(value):
    if value is None or pd.isna(value):
        return ""
    text = str(value).strip().upper()
    return "" if text in {"NAN", "NONE", "NULL", "<NA>"} else text


def valid_bool(value):
    value = clean(value)
    if value in {"TRUE", "YES", "Y", "1", "1.0"}:
        return True
    if value in {"FALSE", "NO", "N", "0", "0.0"}:
        return False
    return None


def decimal_equal(a, b):
    try:
        x = Decimal(clean(a))
        y = Decimal(clean(b))
        return x.is_finite() and y.is_finite() and x == y
    except (InvalidOperation, ValueError):
        return False


def canonical_ok(row) -> bool:
    period_end = clean(row.get("period_end"))
    if period_end and period_end != "NOT_APPLICABLE":
        if len(period_end) != 10 or period_end[4] != "-" or period_end[7] != "-":
            return False
    for field in NUMERIC_FIELDS:
        raw = clean(row.get(field))
        if not raw:
            return False
        try:
            number = Decimal(raw)
        except InvalidOperation:
            return False
        if not number.is_finite():
            return False
    return True


def derived_human_midpoint(row):
    low = row.get("human_guidance_low", row.get("human_low"))
    high = row.get("human_guidance_high", row.get("human_high"))
    if not decimal_equal(low, low) or clean(high) == "":
        return None
    try:
        left = Decimal(clean(low))
        right = Decimal(clean(high))
    except (InvalidOperation, ValueError):
        return None
    if right < left:
        return None
    return (left + right) / Decimal("2")


def exact_record(row):
    if not canonical_ok(row):
        return False
    for field in TEXT_FIELDS:
        pred = clean(row.get(field))
        human = clean(row.get("human_" + field))
        if not pred or not human or pred != human:
            return False
    midpoint = derived_human_midpoint(row)
    if midpoint is None:
        return False
    scored = dict(row)
    scored["human_guidance_midpoint"] = str(midpoint)
    for field in ("guidance_low", "guidance_high"):
        human_key = "human_" + field
        if human_key not in scored or clean(scored.get(human_key)) == "":
            alt = "human_low" if field == "guidance_low" else "human_high"
            scored[human_key] = scored.get(alt)
        if not decimal_equal(scored.get(field), scored.get(human_key)):
            return False
    if not decimal_equal(scored.get("guidance_midpoint"), scored.get("human_guidance_midpoint")):
        return False
    return True


def wilson_interval(successes, total, z=1.95996398454):
    if total == 0:
        return None, None
    p = successes / total
    d = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / d
    half = z * sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / d
    return max(0, centre - half), min(1, centre + half)


def score_validation(rows, required_prediction_ids):
    required = set(required_prediction_ids)
    seen = set()
    seen_evidence = set()
    accepted = []
    reviewed = 0

    for row in rows:
        if row.get("partition") != "validation":
            continue

        evidence = clean(row.get("evidence_id"))
        pid = str(row.get("prediction_id", "")).strip()

        if not evidence or not pid:
            raise ValueError("Missing provenance")

        if pid in seen:
            raise ValueError("Duplicate prediction ID")
        seen.add(pid)
        if evidence in seen_evidence:
            raise ValueError("Duplicate evidence ID")
        seen_evidence.add(evidence)

        if not clean(row.get("human_reviewer")):
            continue

        if valid_bool(row.get("review_locked")) is not True:
            continue

        truth = valid_bool(row.get("human_is_valid_guidance"))
        if truth is None:
            continue

        reviewed += 1

        if pid in required:
            accepted.append((pid, truth, exact_record(row)))

    covered = {x[0] for x in accepted}
    n = len(accepted)
    tp = sum(int(x[1]) for x in accepted)
    exact = sum(int(x[1] and x[2]) for x in accepted)

    precision = tp / n if n else None
    accuracy = exact / n if n else None

    if not required:
        status = "INSUFFICIENT_ACCEPTED_PREDICTIONS"
    elif reviewed < MIN_REVIEWED or required - covered:
        status = "HUMAN_REVIEW_REQUIRED"
    elif n < MIN_ACCEPTED_REVIEWED:
        status = "INSUFFICIENT_VALIDATION_SAMPLE"
    elif precision < MIN_PRECISION or accuracy < MIN_EXACT:
        status = "QUALITY_GATE_FAILED"
    else:
        status = "VALIDATED"

    return {
        "status": status,
        "reviewed": reviewed,
        "accepted_reviewed": n,
        "missing_required": len(required - covered),
        "precision": precision,
        "exact_accuracy": accuracy,
        "precision_ci95": wilson_interval(tp, n),
        "exact_ci95": wilson_interval(exact, n),
        "passed_gate": status == "VALIDATED",
    }
