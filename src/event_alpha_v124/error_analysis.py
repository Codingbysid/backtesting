"""Diagnostic comparison of locked human labels with private parser records."""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation

from src.event_alpha_v124.decision import engineering_decision

SCALES = {
    "ACTUAL": Decimal("1"),
    "THOUSAND": Decimal("1000"),
    "MILLION": Decimal("1000000"),
    "BILLION": Decimal("1000000000"),
}


def amount(value, unit="ACTUAL"):
    if value is None or str(value).strip() == "":
        return None
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite():
        return None
    scale = SCALES.get(str(unit or "ACTUAL").upper())
    if scale is None:
        return None
    return number * scale


def numeric_agreement(human_low, human_high, parser_low, parser_high):
    values = (human_low, human_high, parser_low, parser_high)
    if any(value is None for value in values):
        return None
    return human_low == parser_low and human_high == parser_high


def _human_metrics(payload):
    classification = payload.get("classification")
    metrics = []
    if classification in {"ANNUAL_REVENUE", "BOTH"}:
        metrics.append("REVENUE")
    if classification in {"ANNUAL_EPS", "BOTH"}:
        metrics.append("EPS")
    return metrics


def comparable_pairs(records):
    confirmed = [
        row for row in records
        if row.get("status") == "LOCKED"
        and row.get("human_classification") in {"ANNUAL_REVENUE", "ANNUAL_EPS", "BOTH"}
        and str(row.get("fiscal_year") or "").strip()
        and str(row.get("fiscal_unknown") or "") != "YES"
    ]
    pairs = 0
    used = set()
    for i, left in enumerate(confirmed):
        for right in confirmed[i + 1:]:
            key = tuple(sorted((left["evidence_id"], right["evidence_id"])))
            if key in used:
                continue
            if left.get("issuer_id") != right.get("issuer_id"):
                continue
            if left.get("accession_number") == right.get("accession_number"):
                continue
            if str(left.get("fiscal_year")) != str(right.get("fiscal_year")):
                continue
            used.add(key)
            pairs += 1
    return pairs


def analyze(queue, private, labels, integrity_ok, evidence_ok=None):
    by_id = {row["evidence_id"]: row for row in private}
    queue_by_id = {row["evidence_id"]: row for row in queue}
    evidence_ok = evidence_ok or {}
    records = []
    for label in labels:
        item = queue_by_id.get(label["evidence_id"])
        if item is None or item.get("partition") != "development":
            continue
        payload = json.loads(label["payload"]) if isinstance(label["payload"], str) else label["payload"]
        pred = by_id.get(label["evidence_id"], {})
        reasons = []
        metric_comparisons = []
        human_metrics = _human_metrics(payload)
        parser_accepted = pred.get("classification") == "ACCEPTED_ANNUAL_FORECAST"
        if label["status"] == "UNCERTAIN" or payload.get("classification") == "INSUFFICIENT":
            reasons.append("INSUFFICIENT_EVIDENCE")
        elif payload.get("classification") in {"HISTORICAL", "QUARTERLY_ONLY", "WITHDRAWAL"} and not parser_accepted:
            reasons.append("GENUINE_NON_GUIDANCE")
        elif human_metrics and not parser_accepted:
            reasons.append("MISSED_GUIDANCE")
            if pred.get("metric") and pred.get("metric") not in human_metrics:
                reasons.append("MISSED_METRIC")
        elif parser_accepted and not human_metrics:
            reasons.append("FALSE_ACCEPTANCE")
        elif parser_accepted and human_metrics:
            reasons.append("TRUE_ACCEPTANCE")

        if "REVENUE" in human_metrics:
            human_low = amount(payload.get("revenue_low") or payload.get("revenue_point"), payload.get("revenue_unit") or "ACTUAL")
            human_high = amount(payload.get("revenue_high") or payload.get("revenue_point"), payload.get("revenue_unit") or "ACTUAL")
            parser_low = amount(pred.get("guidance_low"), "ACTUAL") if pred.get("metric") == "REVENUE" else None
            parser_high = amount(pred.get("guidance_high"), "ACTUAL") if pred.get("metric") == "REVENUE" else None
            agree = numeric_agreement(human_low, human_high, parser_low, parser_high)
            comparison = {"metric": "REVENUE", "numeric_agreement": agree}
            if agree is False:
                reasons.append("NUMERIC_ASSOCIATION_ERROR")
            if payload.get("revenue_currency") and pred.get("currency") and payload.get("revenue_currency") != pred.get("currency"):
                reasons.append("CURRENCY_ERROR")
            if payload.get("revenue_scope") == "SEGMENT":
                reasons.append("SCOPE_ERROR")
            metric_comparisons.append(comparison)
        if "EPS" in human_metrics:
            human_low = amount(payload.get("eps_low") or payload.get("eps_point"), "ACTUAL")
            human_high = amount(payload.get("eps_high") or payload.get("eps_point"), "ACTUAL")
            parser_low = amount(pred.get("guidance_low"), "ACTUAL") if pred.get("metric") == "EPS" else None
            parser_high = amount(pred.get("guidance_high"), "ACTUAL") if pred.get("metric") == "EPS" else None
            agree = numeric_agreement(human_low, human_high, parser_low, parser_high)
            comparison = {"metric": "EPS", "numeric_agreement": agree}
            if agree is False:
                reasons.append("NUMERIC_ASSOCIATION_ERROR")
            if payload.get("eps_currency") and pred.get("currency") and payload.get("eps_currency") != pred.get("currency"):
                reasons.append("CURRENCY_ERROR")
            if payload.get("eps_basis") and pred.get("accounting_basis"):
                if str(payload.get("eps_basis")).upper() != str(pred.get("accounting_basis")).upper():
                    reasons.append("ACCOUNTING_BASIS_ERROR")
            if payload.get("eps_share") and pred.get("per_share_basis"):
                if str(payload.get("eps_share")).upper() != str(pred.get("per_share_basis")).upper():
                    reasons.append("PER_SHARE_BASIS_ERROR")
            metric_comparisons.append(comparison)

        if payload.get("fiscal_year") and pred.get("fiscal_year") not in {None, ""}:
            if str(payload.get("fiscal_year")).split(".")[0] != str(pred.get("fiscal_year")).split(".")[0]:
                reasons.append("FISCAL_PERIOD_ERROR")
        if payload.get("action") == "PREVIOUS_ONLY" and pred.get("guidance_role") == "CURRENT":
            reasons.append("CURRENT_PREVIOUS_CONFUSION")
        if pred.get("classification") == "REJECTED_DUPLICATE" and human_metrics:
            reasons.append("DUPLICATE_ERROR")

        records.append({
            "evidence_id": label["evidence_id"],
            "issuer_id": item.get("issuer_id"),
            "accession_number": item.get("accession_number"),
            "status": label["status"],
            "human_classification": payload.get("classification"),
            "fiscal_year": payload.get("fiscal_year"),
            "fiscal_unknown": payload.get("fiscal_unknown"),
            "reasons": list(dict.fromkeys(reasons)),
            "metric_comparisons": metric_comparisons,
            "source_sufficient": bool(evidence_ok.get(label["evidence_id"], True)),
        })

    locked = [row for row in labels if row["status"] == "LOCKED"]
    decisive = [
        row for row in records
        if row["status"] == "LOCKED" and row["human_classification"] not in {None, "", "INSUFFICIENT"}
    ]
    misses = []
    seen_miss = set()
    for row in decisive:
        if "MISSED_GUIDANCE" not in row["reasons"]:
            continue
        if row["evidence_id"] in seen_miss:
            continue
        seen_miss.add(row["evidence_id"])
        mechanism = "MISSED_GUIDANCE"
        for candidate in (
            "NUMERIC_ASSOCIATION_ERROR",
            "CURRENCY_ERROR",
            "FISCAL_PERIOD_ERROR",
            "ACCOUNTING_BASIS_ERROR",
            "MISSED_METRIC",
        ):
            if candidate in row["reasons"]:
                mechanism = candidate
                break
        misses.append({
            "evidence_id": row["evidence_id"],
            "issuer_id": row["issuer_id"],
            "mechanism": mechanism,
            "deterministically_repairable": bool(row.get("source_sufficient")),
            "causal_evidence": bool(row.get("source_sufficient")),
        })
    pairs = comparable_pairs(records)
    unresolved = len({miss["evidence_id"] for miss in misses}) >= 3
    verdict = engineering_decision(len(decisive), misses, pairs, integrity_ok, unresolved)
    reason_counts = {}
    for row in records:
        for reason in row["reasons"]:
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
    summary = {
        "reviewed": len(records),
        "locked": len(locked),
        "uncertain": sum(row["status"] == "UNCERTAIN" for row in labels),
        "decisive": len(decisive),
        "distinct_issuers": len({row["issuer_id"] for row in records}),
        "genuine_annual_revenue": sum(row["human_classification"] in {"ANNUAL_REVENUE", "BOTH"} for row in decisive),
        "genuine_annual_eps": sum(row["human_classification"] in {"ANNUAL_EPS", "BOTH"} for row in decisive),
        "genuine_comparable_pairs": pairs,
        "missed_forecasts": sum("MISSED_GUIDANCE" in row["reasons"] for row in records),
        "incorrect_acceptances": sum("FALSE_ACCEPTANCE" in row["reasons"] for row in records),
        "correct_acceptances": sum("TRUE_ACCEPTANCE" in row["reasons"] for row in records),
        "correctly_rejected": sum("GENUINE_NON_GUIDANCE" in row["reasons"] for row in records),
        "most_common_errors": sorted(reason_counts.items(), key=lambda item: (-item[1], item[0])),
        "engineering_verdict": verdict,
        "formal_validation": "UNMEASURED",
        "formal_extraction_validation": "INSUFFICIENT_ACCEPTED_PREDICTIONS",
        "note": "Enriched diagnostic sample. Not population precision, recall, or validation accuracy.",
        "records": records,
    }
    return summary
