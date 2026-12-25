"""Diagnostic comparison of locked human labels with private parser records."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from src.event_alpha_v124.decision import engineering_decision, qualifies_for_repair

SCALES = {
    "ACTUAL": Decimal("1"),
    "THOUSAND": Decimal("1000"),
    "MILLION": Decimal("1000000"),
    "BILLION": Decimal("1000000000"),
}

UNKNOWN = {
    "",
    "NONE",
    "NULL",
    "UNKNOWN",
    "UNRESOLVED",
    "NAN",
    "<NA>",
    "UNSPECIFIED",
}

SCOPE_MAP = {
    "TOTAL_COMPANY": "CONSOLIDATED",
    "CONSOLIDATED": "CONSOLIDATED",
    "COMPANY": "CONSOLIDATED",
    "SEGMENT": "SEGMENT",
}


def clean(value):
    if value is None:
        return None
    text = str(value).strip().upper()
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    return None if text in UNKNOWN else text


def numeric(value):
    if value is None or str(value).strip() == "":
        return None
    try:
        number = Decimal(str(value).replace(",", "").strip())
        return number if number.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def timestamp(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return None
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


def amount(value, unit="ACTUAL"):
    number = numeric(value)
    if number is None:
        return None
    scale = SCALES.get(str(unit or "").upper())
    if scale is None:
        return None
    return number * scale


def numeric_agreement(human_low, human_high, parser_low, parser_high):
    values = (human_low, human_high, parser_low, parser_high)
    if any(value is None for value in values):
        return None
    return human_low == parser_low and human_high == parser_high


def _scope(value):
    cleaned = clean(value)
    if cleaned is None:
        return None
    return SCOPE_MAP.get(cleaned, cleaned)


def forecast_identity(row):
    fields = (
        "issuer_id",
        "metric",
        "fiscal_year",
        "period_end",
        "currency",
        "reporting_scope",
        "accounting_basis",
        "per_share_basis",
        "metric_definition",
    )
    values = []
    for field in fields:
        raw = row.get(field)
        if field == "reporting_scope":
            values.append(_scope(raw) if clean(raw) != "NOT_APPLICABLE" else "NOT_APPLICABLE")
        else:
            values.append(clean(raw))
    if any(value is None for value in values):
        return None
    return tuple(values)


def eligible_forecast(row):
    if row.get("status") != "LOCKED":
        return False
    if row.get("action") not in {"CURRENT", "RAISED", "LOWERED", "REAFFIRMED"}:
        return False
    if not row.get("source_verified"):
        return False
    if forecast_identity(row) is None:
        return False
    if timestamp(row.get("known_at")) is None:
        return False
    if clean(row.get("fiscal_evidence")) == "INFERRED":
        return False
    low = numeric(row.get("low"))
    high = numeric(row.get("high"))
    if low is None or high is None or low > high:
        return False
    return True


def _blocked_by_intervening(previous, current, events):
    start = timestamp(previous["known_at"])
    end = timestamp(current["known_at"])
    identity_keys = ("issuer_id", "metric", "fiscal_year", "period_end")
    for event in events:
        known = timestamp(event.get("known_at"))
        if known is None or not (start < known < end):
            continue
        if any(clean(event.get(key)) != clean(previous.get(key)) for key in identity_keys if key != "period_end"):
            continue
        if clean(event.get("period_end")) not in {None, clean(previous.get("period_end"))}:
            continue
        if event.get("classification") == "WITHDRAWAL" or event.get("action") in {"WITHDRAWN", "UNKNOWN"}:
            return True
        if event.get("status") == "UNCERTAIN" or event.get("classification") == "INSUFFICIENT":
            return True
    return False


def adjacent_comparable_pairs(rows, events=None):
    events = events or rows
    groups = defaultdict(list)
    seen = set()
    for row in rows:
        if not eligible_forecast(row):
            continue
        identity = forecast_identity(row)
        dedupe = (identity, row.get("accession_number"), str(numeric(row.get("low"))), str(numeric(row.get("high"))))
        if dedupe in seen:
            continue
        seen.add(dedupe)
        groups[identity].append(row)

    pairs = []
    for identity, group in groups.items():
        ordered = sorted(group, key=lambda row: timestamp(row["known_at"]))
        for previous, current in zip(ordered, ordered[1:]):
            if previous["accession_number"] == current["accession_number"]:
                continue
            if timestamp(previous["known_at"]) >= timestamp(current["known_at"]):
                continue
            if _blocked_by_intervening(previous, current, events):
                continue
            old_mid = (numeric(previous["low"]) + numeric(previous["high"])) / Decimal("2")
            new_mid = (numeric(current["low"]) + numeric(current["high"])) / Decimal("2")
            pairs.append({
                "identity": identity,
                "previous_evidence": previous["evidence_id"],
                "current_evidence": current["evidence_id"],
                "previous_midpoint": str(old_mid),
                "current_midpoint": str(new_mid),
                "direction": "UP" if new_mid > old_mid else "DOWN" if new_mid < old_mid else "UNCHANGED",
                "adjacency": "REVIEWED_CARDS_ONLY",
                "causal_revision": False,
                "status": "CONFIRMED_REVIEWED_PAIR",
            })
    return pairs


def comparable_pairs(records):
    return len(adjacent_comparable_pairs(records))


def independent_pair_count(pairs):
    chosen = []
    used = set()
    for pair in pairs:
        ends = {pair["previous_evidence"], pair["current_evidence"]}
        if ends & used:
            continue
        chosen.append(pair)
        used |= ends
    return len(chosen)


def potential_pairs(rows):
    groups = defaultdict(list)
    for row in rows:
        if row.get("status") != "LOCKED":
            continue
        if row.get("classification") not in {"ANNUAL_REVENUE", "ANNUAL_EPS", "BOTH"} and not row.get("metric"):
            continue
        year = clean(row.get("fiscal_year"))
        issuer = clean(row.get("issuer_id"))
        metric = clean(row.get("metric"))
        if not issuer or not year or not metric:
            continue
        groups[(issuer, metric, year)].append(row)
    pairs = []
    for key, group in groups.items():
        ordered = sorted(group, key=lambda row: str(row.get("known_at") or ""))
        for previous, current in zip(ordered, ordered[1:]):
            if previous.get("accession_number") == current.get("accession_number"):
                continue
            if eligible_forecast(previous) and eligible_forecast(current) and forecast_identity(previous) == forecast_identity(current):
                continue
            pairs.append({
                "identity": key,
                "previous_evidence": previous["evidence_id"],
                "current_evidence": current["evidence_id"],
                "status": "POTENTIAL_PAIR_ONLY",
            })
    return pairs


def compare_metric(human, prediction):
    if human.get("uncertain"):
        return "INSUFFICIENT_EVIDENCE"
    if not human.get("source_verified"):
        return "INSUFFICIENT_EVIDENCE"
    if not human.get("present"):
        if prediction and prediction.get("accepted"):
            return "FALSE_ACCEPTANCE"
        return "CORRECT_REJECTION"
    if prediction is None:
        return "MISSED_GUIDANCE"
    if prediction.get("metric") != human.get("metric"):
        return "MISSED_METRIC"
    if not prediction.get("accepted"):
        return "MISSED_GUIDANCE"

    required = (
        "currency",
        "fiscal_year",
        "period_end",
        "reporting_scope",
        "accounting_basis",
        "per_share_basis",
        "metric_definition",
    )
    for field in required:
        observed = _scope(human.get(field)) if field == "reporting_scope" else clean(human.get(field))
        predicted = _scope(prediction.get(field)) if field == "reporting_scope" else clean(prediction.get(field))
        if observed is None:
            return "INCOMPLETE_HUMAN_EVIDENCE"
        if observed != predicted:
            return "INCORRECT_ACCEPTANCE"
    for field in ("low", "high"):
        observed = numeric(human.get(field))
        predicted = numeric(prediction.get(field))
        if observed is None:
            return "INCOMPLETE_HUMAN_EVIDENCE"
        if observed != predicted:
            return "NUMERIC_ASSOCIATION_ERROR"
    if clean(human.get("action")) and clean(prediction.get("guidance_role")):
        human_role = "PREVIOUS" if clean(human.get("action")) == "PREVIOUS_ONLY" else "CURRENT"
        if human_role != clean(prediction.get("guidance_role")) and clean(prediction.get("guidance_role")) not in {None, "CURRENT"}:
            return "INCORRECT_ACCEPTANCE"
    return "TRUE_ACCEPTANCE"


def _human_metrics(classification):
    metrics = []
    if classification in {"ANNUAL_REVENUE", "BOTH"}:
        metrics.append("REVENUE")
    if classification in {"ANNUAL_EPS", "BOTH"}:
        metrics.append("EPS")
    return metrics


def _normalized_human(item, payload, metric, status, source_verified):
    prefix = "revenue" if metric == "REVENUE" else "eps"
    unit = payload.get("revenue_unit") if metric == "REVENUE" else "ACTUAL"
    low = payload.get(f"{prefix}_low") or payload.get(f"{prefix}_point")
    high = payload.get(f"{prefix}_high") or payload.get(f"{prefix}_point")
    if metric == "REVENUE":
        low_n = amount(low, unit) if clean(unit) else None
        high_n = amount(high, unit) if clean(unit) else None
    else:
        low_n = numeric(low)
        high_n = numeric(high)
    scope = payload.get("revenue_scope") if metric == "REVENUE" else payload.get("eps_scope")
    basis = "NOT_APPLICABLE" if metric == "REVENUE" else payload.get("eps_basis")
    share = "NOT_APPLICABLE" if metric == "REVENUE" else payload.get("eps_share")
    currency = payload.get(f"{prefix}_currency")
    period_unknown = str(payload.get("fiscal_unknown") or "") == "YES" or str(payload.get("period_unknown") or "") == "YES"
    return {
        "evidence_id": item["evidence_id"],
        "issuer_id": item.get("issuer_id"),
        "accession_number": item.get("accession_number"),
        "known_at": item.get("acceptance_timestamp"),
        "status": status,
        "classification": payload.get("classification"),
        "metric": metric,
        "present": True,
        "uncertain": status == "UNCERTAIN" or payload.get("classification") == "INSUFFICIENT",
        "source_verified": bool(source_verified),
        "action": payload.get("action"),
        "fiscal_year": None if period_unknown else payload.get("fiscal_year"),
        "period_end": None if period_unknown else payload.get("period_end"),
        "fiscal_evidence": payload.get("fiscal_evidence"),
        "currency": currency,
        "reporting_scope": scope,
        "accounting_basis": basis,
        "per_share_basis": share,
        "metric_definition": metric,
        "low": None if low_n is None else str(low_n),
        "high": None if high_n is None else str(high_n),
        "numeric_sufficient": payload.get("numeric_sufficient"),
    }


def _prediction_view(pred, metric):
    if not pred or clean(pred.get("metric")) != metric:
        return None
    unit = str(pred.get("unit") or "").upper()
    low = numeric(pred.get("guidance_low"))
    high = numeric(pred.get("guidance_high"))
    # Parser revenue bounds are already stored in actual currency units.
    if metric == "EPS":
        low = numeric(pred.get("guidance_low"))
        high = numeric(pred.get("guidance_high"))
    return {
        "metric": metric,
        "accepted": pred.get("classification") == "ACCEPTED_ANNUAL_FORECAST",
        "classification": pred.get("classification"),
        "currency": pred.get("currency"),
        "fiscal_year": pred.get("fiscal_year"),
        "period_end": pred.get("period_end"),
        "reporting_scope": pred.get("reporting_scope"),
        "accounting_basis": "NOT_APPLICABLE" if metric == "REVENUE" else pred.get("accounting_basis"),
        "per_share_basis": "NOT_APPLICABLE" if metric == "REVENUE" else pred.get("per_share_basis"),
        "metric_definition": metric,
        "low": None if low is None else str(low),
        "high": None if high is None else str(high),
        "guidance_role": pred.get("guidance_role"),
        "unit": unit,
    }


def _repair_error(metric_row, outcome, source_verified):
    mechanism = None
    explicit = False
    if outcome == "NUMERIC_ASSOCIATION_ERROR":
        mechanism = "NUMERIC_ASSOCIATION_ERROR"
        explicit = numeric(metric_row.get("low")) is not None and numeric(metric_row.get("high")) is not None
    elif outcome == "INCORRECT_ACCEPTANCE":
        mechanism = None
    elif outcome in {"MISSED_GUIDANCE", "MISSED_METRIC"}:
        if (
            metric_row.get("numeric_sufficient") == "YES"
            and clean(metric_row.get("fiscal_evidence")) == "EXPLICIT"
            and clean(metric_row.get("currency"))
            and clean(metric_row.get("period_end"))
            and numeric(metric_row.get("low")) is not None
        ):
            mechanism = "EXPLICIT_METRIC_MISSED" if outcome == "MISSED_METRIC" else None
            explicit = mechanism is not None
    error = {
        "evidence_id": metric_row["evidence_id"],
        "issuer_id": metric_row["issuer_id"],
        "mechanism": mechanism,
        "human_confirmed": True,
        "source_verified": bool(source_verified),
        "explicit_evidence": bool(explicit),
        "causal_evidence": bool(explicit and source_verified),
        "requires_future_data": False,
        "deterministically_repairable": False,
    }
    error["deterministically_repairable"] = qualifies_for_repair(error)
    return error


def analyze(queue, private, labels, integrity_ok, evidence_ok=None, amendments=None):
    by_id = {row["evidence_id"]: row for row in private}
    queue_by_id = {row["evidence_id"]: row for row in queue}
    evidence_ok = evidence_ok or {}
    amendments = amendments or {}
    records = []
    metric_rows = []
    forecast_rows = []
    events = []

    for label in labels:
        item = queue_by_id.get(label["evidence_id"])
        if item is None or item.get("partition") != "development":
            continue
        payload = json.loads(label["payload"]) if isinstance(label["payload"], str) else dict(label["payload"])
        extra = amendments.get(label["evidence_id"])
        if extra and label["status"] == "LOCKED":
            for key, value in extra.items():
                if key not in payload or str(payload.get(key) or "").strip() == "":
                    payload[key] = value
        source_verified = evidence_ok.get(label["evidence_id"], False) is True
        pred = by_id.get(label["evidence_id"], {})
        classification = payload.get("classification")
        reasons = []
        comparisons = []
        human_metrics = _human_metrics(classification)
        if not source_verified or label["status"] == "UNCERTAIN" or classification == "INSUFFICIENT":
            reasons.append("INSUFFICIENT_EVIDENCE")
        elif classification == "QUARTERLY_ONLY":
            reasons.append("QUARTERLY_ONLY")
        elif classification == "WITHDRAWAL":
            reasons.append("WITHDRAWAL")
        elif classification == "HISTORICAL":
            reasons.append("GENUINE_NON_GUIDANCE")

        scored_metrics = human_metrics or ([clean(pred.get("metric"))] if pred.get("classification") == "ACCEPTED_ANNUAL_FORECAST" and clean(pred.get("metric")) else [])
        if not human_metrics and pred.get("classification") == "ACCEPTED_ANNUAL_FORECAST":
            scored_metrics = [clean(pred.get("metric"))] if clean(pred.get("metric")) else []

        for metric in ("REVENUE", "EPS"):
            present = metric in human_metrics
            if not present and not (pred.get("classification") == "ACCEPTED_ANNUAL_FORECAST" and clean(pred.get("metric")) == metric):
                continue
            human = _normalized_human(item, payload, metric, label["status"], source_verified)
            human["present"] = present
            if not present:
                human["uncertain"] = label["status"] == "UNCERTAIN" or classification == "INSUFFICIENT" or not source_verified
            prediction = _prediction_view(pred, metric)
            outcome = compare_metric(human, prediction)
            if prediction is None and present and clean(pred.get("metric")) not in {None, metric}:
                reasons.append("MISSED_METRIC")
            if pred.get("classification") == "REJECTED_DUPLICATE" and present:
                # A correctly rejected duplicate can still contain genuine guidance.
                pass
            comparisons.append({"metric": metric, "outcome": outcome})
            reasons.append(outcome)
            metric_rows.append({**human, "outcome": outcome, "card_classification": classification})
            if present:
                forecast_rows.append(human)

        events.append({
            "evidence_id": item["evidence_id"],
            "issuer_id": item.get("issuer_id"),
            "metric": human_metrics[0] if len(human_metrics) == 1 else None,
            "fiscal_year": payload.get("fiscal_year"),
            "period_end": payload.get("period_end"),
            "known_at": item.get("acceptance_timestamp"),
            "classification": classification,
            "action": payload.get("action"),
            "status": label["status"],
        })
        records.append({
            "evidence_id": label["evidence_id"],
            "issuer_id": item.get("issuer_id"),
            "accession_number": item.get("accession_number"),
            "status": label["status"],
            "human_classification": classification,
            "fiscal_year": payload.get("fiscal_year"),
            "reasons": list(dict.fromkeys(reasons)),
            "metric_comparisons": comparisons,
            "source_verified": source_verified,
        })

    locked = [row for row in labels if row["status"] == "LOCKED"]
    decisive = [
        row for row in records
        if row["status"] == "LOCKED" and row["human_classification"] not in {None, "", "INSUFFICIENT"} and row.get("source_verified")
    ]
    confirmed_pairs = adjacent_comparable_pairs(forecast_rows, events)
    potential = potential_pairs(forecast_rows)
    independent = independent_pair_count(confirmed_pairs)

    misses = []
    seen = set()
    for row in metric_rows:
        if row.get("outcome") not in {"MISSED_GUIDANCE", "MISSED_METRIC", "NUMERIC_ASSOCIATION_ERROR", "INCORRECT_ACCEPTANCE"}:
            continue
        if row["status"] != "LOCKED":
            continue
        key = (row["evidence_id"], row["metric"])
        if key in seen:
            continue
        seen.add(key)
        error = _repair_error(row, row["outcome"], row.get("source_verified"))
        if error.get("mechanism"):
            misses.append(error)

    repairable = [miss for miss in misses if qualifies_for_repair(miss)]
    unresolved = any(row.get("outcome") in {"MISSED_GUIDANCE", "MISSED_METRIC", "INCORRECT_ACCEPTANCE", "NUMERIC_ASSOCIATION_ERROR"} for row in metric_rows) and not repairable
    if repairable:
        unresolved = False
    verdict = engineering_decision(len(decisive), repairable, independent, integrity_ok, unresolved)

    outcomes = [comp["outcome"] for row in records for comp in row["metric_comparisons"]]
    summary = {
        "reviewed": len(records),
        "cards_reviewed": len(records),
        "locked": len(locked),
        "uncertain": sum(row["status"] == "UNCERTAIN" for row in labels),
        "decisive": len(decisive),
        "decisive_cards": len(decisive),
        "distinct_issuers": len({row["issuer_id"] for row in records}),
        "human_confirmed_annual_metrics": sum(1 for row in metric_rows if row.get("present") and row.get("status") == "LOCKED"),
        "genuine_annual_revenue": sum(1 for row in metric_rows if row.get("metric") == "REVENUE" and row.get("present") and row.get("status") == "LOCKED"),
        "genuine_annual_eps": sum(1 for row in metric_rows if row.get("metric") == "EPS" and row.get("present") and row.get("status") == "LOCKED"),
        "exact_accepted_metrics": outcomes.count("TRUE_ACCEPTANCE"),
        "accepted_incorrect_metrics": outcomes.count("INCORRECT_ACCEPTANCE") + outcomes.count("NUMERIC_ASSOCIATION_ERROR") + outcomes.count("FALSE_ACCEPTANCE"),
        "missed_metrics": outcomes.count("MISSED_GUIDANCE") + outcomes.count("MISSED_METRIC"),
        "genuine_non_guidance": sum(row["human_classification"] == "HISTORICAL" for row in decisive),
        "quarterly_only": sum(row["human_classification"] == "QUARTERLY_ONLY" for row in records),
        "withdrawals": sum(row["human_classification"] == "WITHDRAWAL" for row in records),
        "insufficient_evidence": sum("INSUFFICIENT_EVIDENCE" in row["reasons"] for row in records),
        "potential_revision_pairs": len(potential),
        "confirmed_comparable_pairs": len(confirmed_pairs),
        "independent_confirmed_pairs": independent,
        "genuine_comparable_pairs": independent,
        "causal_revisions_claimed": 0,
        "adjacency_scope": "REVIEWED_CARDS_ONLY",
        "systematic_mechanisms": sorted({miss["mechanism"] for miss in repairable}),
        "missed_forecasts": outcomes.count("MISSED_GUIDANCE") + outcomes.count("MISSED_METRIC"),
        "incorrect_acceptances": outcomes.count("FALSE_ACCEPTANCE") + outcomes.count("INCORRECT_ACCEPTANCE") + outcomes.count("NUMERIC_ASSOCIATION_ERROR"),
        "correct_acceptances": outcomes.count("TRUE_ACCEPTANCE"),
        "correctly_rejected": outcomes.count("CORRECT_REJECTION"),
        "engineering_verdict": verdict,
        "formal_validation": "UNMEASURED",
        "formal_extraction_validation": "INSUFFICIENT_ACCEPTED_PREDICTIONS",
        "note": "Enriched diagnostic sample. Not population precision, recall, or validation accuracy.",
        "records": records,
        "metric_comparisons": [
            {
                "evidence_id": row["evidence_id"],
                "issuer_id": row["issuer_id"],
                "metric": row["metric"],
                "outcome": row["outcome"],
            }
            for row in metric_rows
        ],
        "confirmed_pairs": confirmed_pairs,
        "potential_pairs": potential,
    }
    return summary


def copyable_summary(summary):
    lines = [
        "Event Alpha V12.4.1 diagnostic summary",
        f"Engineering verdict: {summary.get('engineering_verdict')}",
        "Formal extraction validation: INSUFFICIENT_ACCEPTED_PREDICTIONS",
        f"Cards reviewed: {summary.get('cards_reviewed', summary.get('reviewed'))}",
        f"Decisive cards: {summary.get('decisive_cards', summary.get('decisive'))}",
        f"Uncertain cards: {summary.get('uncertain')}",
        f"Verified annual revenue metrics: {summary.get('genuine_annual_revenue')}",
        f"Verified annual EPS metrics: {summary.get('genuine_annual_eps')}",
        f"Exact accepted metrics: {summary.get('exact_accepted_metrics')}",
        f"Accepted but incorrect metrics: {summary.get('accepted_incorrect_metrics')}",
        f"Missed metrics: {summary.get('missed_metrics')}",
        f"Genuine non-guidance: {summary.get('genuine_non_guidance')}",
        f"Quarterly-only guidance: {summary.get('quarterly_only')}",
        f"Withdrawals: {summary.get('withdrawals')}",
        f"Insufficient evidence: {summary.get('insufficient_evidence')}",
        f"Potential revision pairs: {summary.get('potential_revision_pairs')}",
        f"Confirmed comparable pairs: {summary.get('confirmed_comparable_pairs')}",
        f"Independent confirmed pairs: {summary.get('independent_confirmed_pairs')}",
        f"Systematic mechanisms: {', '.join(summary.get('systematic_mechanisms') or []) or 'none'}",
        "Adjacency scope: REVIEWED_CARDS_ONLY",
        "Causal full-history revisions: not claimed",
        "Formal extraction accuracy: UNMEASURED",
        "This enriched sample is not population precision, recall, or validation evidence.",
    ]
    return "\n".join(lines)
