"""Two-stage V12.2 guidance extraction."""

from __future__ import annotations

import re
from decimal import Decimal

from src.event_alpha_v122.discovery import METRIC, classify_region, is_guidance_heading
from src.event_alpha_v122.document_context import extract_document_context, sanitize_text
from src.event_alpha_v122.fiscal_calendar import WEEK_RE, resolve_period
from src.event_alpha_v122.numeric import extract_estimate, midpoint, resolve_currency, resolve_unit, scale_revenue
from src.event_alpha_v122.provenance import PARSER_VERSION, evidence_id, prediction_id
from src.event_alpha_v122.table_parser import extract_table_observations

SENTENCE = re.compile(r"(?<=[.:;])\s+")
GAAP = re.compile(r"\bGAAP\b")
NON_GAAP = re.compile(r"\bnon[- ]gaap\b", re.I)
ADJUSTED = re.compile(r"\badjusted\b", re.I)
DILUTED = re.compile(r"\bdiluted\b", re.I)
BASIC = re.compile(r"\bbasic\b", re.I)
SEGMENT = re.compile(r"\b(segment|division)\b", re.I)
EPS = re.compile(r"\b(earnings per share|diluted eps|eps)\b", re.I)
REVENUE = re.compile(r"\b(revenues?|net sales|total sales)\b", re.I)


def _metric(text):
    if EPS.search(text or ""):
        return "EPS"
    if REVENUE.search(text or ""):
        return "REVENUE"
    return "UNKNOWN"


def _basis(text, metric):
    if metric != "EPS":
        return "NOT_APPLICABLE"
    if BASIC.search(text or "") and not DILUTED.search(text or ""):
        return "BASIC"
    if NON_GAAP.search(text or ""):
        return "NON_GAAP"
    if ADJUSTED.search(text or ""):
        return "ADJUSTED"
    if GAAP.search(text or ""):
        return "GAAP"
    return "UNSPECIFIED"


def _share(text, metric):
    if metric != "EPS":
        return "NOT_APPLICABLE"
    if BASIC.search(text or "") and not DILUTED.search(text or ""):
        return "BASIC"
    if DILUTED.search(text or ""):
        return "DILUTED"
    return "UNSPECIFIED"


def _sentences(text):
    parts = [part.strip() for part in SENTENCE.split(text or "") if part.strip()]
    return parts or ([text] if text else [])


def _associate(sentence):
    """Return metric-specific clauses so one range is not assigned to two metrics."""
    metrics = []
    if REVENUE.search(sentence):
        metrics.append("REVENUE")
    if EPS.search(sentence):
        metrics.append("EPS")
    if len(metrics) <= 1:
        return [(metrics[0] if metrics else "UNKNOWN", sentence)]
    chunks = re.split(r"\b(?:and|;)\b", sentence)
    out = []
    for chunk in chunks:
        metric = _metric(chunk)
        if metric != "UNKNOWN":
            out.append((metric, chunk))
    return out or [("UNKNOWN", sentence)]


def _classify_record(decision, period, estimate, reasons, role):
    if decision.reason in {"DISCLAIMER", "CONSENSUS", "RECONCILIATION_TABLE", "NO_TARGET_METRIC", "NO_FORWARD_EVIDENCE", "HISTORICAL_REGION", "ACTUAL_COLUMN"}:
        return "REJECTED_NON_GUIDANCE"
    if role == "PREVIOUS":
        return "RECONCILIATION_ONLY"
    if role == "WITHDRAWN":
        return "WITHDRAWAL"
    if role == "REAFFIRMED":
        return "REAFFIRMATION"
    if estimate and estimate.get("estimate_type") in {"LOWER_BOUND", "UPPER_BOUND"}:
        return "REJECTED_UNSUPPORTED"
    if reasons:
        return "AMBIGUOUS_GUIDANCE"
    if period.get("period_type") == "QUARTERLY" and period.get("status") == "RESOLVED":
        return "ACCEPTED_QUARTERLY_FORECAST"
    if period.get("period_type") == "ANNUAL" and period.get("status") == "RESOLVED" and role == "CURRENT":
        return "ACCEPTED_ANNUAL_FORECAST"
    if period.get("status") == "ANNUAL_FY_IDENTIFIED_DATE_UNRESOLVED":
        return "AMBIGUOUS_GUIDANCE"
    return "AMBIGUOUS_GUIDANCE"


def _build(meta, observation, document_text, observations):
    text = observation["text"]
    label = observation.get("row_label") or ""
    column = observation.get("column") or ""
    heading = observation.get("heading") or ""
    caption = observation.get("caption") or ""
    local = " ".join(part for part in [label, text] if part)
    context = " ".join(part for part in [heading, caption, column, label, text] if part)
    decision = classify_region(text=text, heading=heading, caption=caption, column=column, row_label=label)
    metric = _metric(context)
    estimate = None if decision.role == "WITHDRAWN" else extract_estimate(text)
    reasons = []
    low = high = mid = None
    unit = "NOT_APPLICABLE"
    estimate_type = "NONE"
    if estimate and estimate.get("reject"):
        reasons.append(estimate["reject"])
        estimate = None
    if decision.eligible and decision.role != "WITHDRAWN":
        if estimate is None:
            reasons.append("UNRESOLVED_RANGE")
        else:
            estimate_type = estimate["estimate_type"]
            if metric == "REVENUE":
                unit, unit_reason = resolve_unit(estimate.get("span"), text, column or label, caption, heading)
                if unit_reason:
                    reasons.append(unit_reason)
                else:
                    low = scale_revenue(estimate["low"], unit)
                    high = scale_revenue(estimate["high"], unit)
            elif metric == "EPS":
                low, high = estimate["low"], estimate["high"]
                unit = "USD_PER_SHARE"
            if estimate_type in {"RANGE", "POINT"}:
                mid = midpoint(low, high)
                if mid is None:
                    reasons.append("UNRESOLVED_RANGE")
            else:
                reasons.append("ONE_SIDED_BOUND")
    currency, currency_reason = resolve_currency(context + " " + document_text[:500], bool(estimate and estimate.get("dollar")))
    if decision.eligible and currency_reason and decision.role != "WITHDRAWN":
        reasons.append(currency_reason)
    basis = _basis(context, metric)
    share = _share(context, metric)
    if metric == "EPS" and basis in {"UNSPECIFIED", "BASIC"}:
        reasons.append("UNKNOWN_ACCOUNTING_BASIS")
    if metric == "EPS" and share != "DILUTED":
        reasons.append("PER_SHARE_BASIS_UNRESOLVED")
    if SEGMENT.search(label) and not re.search(r"\b(total|consolidated)\b", label, re.I):
        reasons.append("NON_CONSOLIDATED_SCOPE")
    period = resolve_period(context, heading, document_text, meta.get("acceptance_timestamp"), meta.get("issuer_id"), meta.get("fiscal_observations") or [], bool(WEEK_RE.search(document_text or "")))
    if period.get("status") != "RESOLVED":
        reasons.append(period.get("status") or "UNRESOLVED_FISCAL_PERIOD")
    classification = _classify_record(decision, period, estimate, reasons if decision.eligible else ["REJECT"], decision.role)
    if not decision.eligible:
        classification = "REJECTED_NON_GUIDANCE"
    confidence = "HIGH" if classification in {"ACCEPTED_ANNUAL_FORECAST", "ACCEPTED_QUARTERLY_FORECAST"} else "LOW"
    locator = observation["locator"]
    doc_hash = meta.get("document_sha256") or ""
    eid = evidence_id(meta.get("cik", ""), meta.get("accession_number", ""), doc_hash, locator)
    prediction = {
        "metric": metric,
        "classification": classification,
        "guidance_low": None if low is None else str(low),
        "guidance_high": None if high is None else str(high),
        "period_end": period.get("period_end"),
        "guidance_role": decision.role,
    }
    return {
        "evidence_id": eid,
        "prediction_id": prediction_id(eid, prediction),
        "parser_version": PARSER_VERSION,
        "issuer_id": meta.get("issuer_id", ""),
        "ticker": meta.get("ticker", ""),
        "cik": str(meta.get("cik", "")).zfill(10),
        "accession_number": meta.get("accession_number", ""),
        "acceptance_timestamp": meta.get("acceptance_timestamp", ""),
        "known_at": meta.get("acceptance_timestamp", ""),
        "document_sha256": doc_hash,
        "source_locator": locator,
        "source_excerpt": sanitize_text(text)[:400],
        "source_type": observation.get("source_type", ""),
        "metric": metric,
        "accounting_basis": basis,
        "period_type": period.get("period_type") or "UNRESOLVED",
        "fiscal_year": period.get("fiscal_year"),
        "period_end": period.get("period_end"),
        "endpoint_source": period.get("endpoint_source"),
        "fiscal_status": period.get("status"),
        "currency": currency or "UNRESOLVED",
        "unit": unit,
        "reporting_scope": "SEGMENT" if "NON_CONSOLIDATED_SCOPE" in reasons else "TOTAL_COMPANY",
        "per_share_basis": share,
        "metric_definition": basis if metric == "EPS" else "REVENUE",
        "guidance_role": decision.role,
        "estimate_type": estimate_type,
        "guidance_low": None if low is None else str(low),
        "guidance_high": None if high is None else str(high),
        "guidance_midpoint": None if mid is None else str(mid),
        "classification": classification,
        "confidence_class": confidence,
        "ambiguity_reason": "|".join(reasons),
        "admission_reason": decision.reason,
    }


def parse_guidance_html(html_text, meta) -> tuple[list[dict], dict]:
    context = extract_document_context(html_text)
    document_text = context["document_text"]
    records = []
    counts = {
        "numeric_cells_scanned": 0,
        "prospective_table_regions": 0,
        "eligible_metric_rows": 0,
        "numeric_ranges_extracted": 0,
        "prospective_paragraph_regions": 0,
    }
    section = ""
    for paragraph in context["paragraphs"]:
        section = paragraph.get("section") or section
        if is_guidance_heading(paragraph["text"]):
            continue
        for sentence in _sentences(paragraph["text"]):
            if not (METRIC.search(sentence) or re.search(r"withdraw", sentence, re.I)):
                continue
            for metric, clause in _associate(sentence):
                decision = classify_region(text=clause, heading=section, caption="", column="", row_label="")
                if decision.eligible:
                    counts["prospective_paragraph_regions"] += 1
                observation = {
                    "text": clause,
                    "row_label": "",
                    "column": "",
                    "heading": section,
                    "caption": "",
                    "locator": f"{paragraph['locator']}/s:{len(records)}",
                    "source_type": "PARAGRAPH",
                }
                # Keep rejected prospective-looking sentences out of the candidate table unless they were eligible.
                if not decision.eligible and decision.reason == "NO_TARGET_METRIC":
                    continue
                if not decision.eligible:
                    continue
                records.append(_build(meta, observation, document_text, meta.get("fiscal_observations") or []))
    for table in context["tables"]:
        observations, table_counts = extract_table_observations(table)
        for key, value in table_counts.items():
            counts[key] = counts.get(key, 0) + value
        for observation in observations:
            records.append(_build(meta, observation, document_text, meta.get("fiscal_observations") or []))
    counts["guidance_candidates"] = len(records)
    counts["economic_guidance_records"] = sum(row["classification"] in {"ACCEPTED_ANNUAL_FORECAST", "ACCEPTED_QUARTERLY_FORECAST", "AMBIGUOUS_GUIDANCE", "REAFFIRMATION", "WITHDRAWAL", "RECONCILIATION_ONLY"} for row in records)
    counts["accepted_predictions"] = sum(row["classification"] == "ACCEPTED_ANNUAL_FORECAST" for row in records)
    return records, counts
