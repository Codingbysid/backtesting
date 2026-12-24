"""V12.3 guidance extraction using metric spans and scoped evidence."""

from __future__ import annotations

import re

import pandas as pd

from src.event_alpha_v122.discovery import classify_region
from src.event_alpha_v122.document_context import extract_document_context, sanitize_text
from src.event_alpha_v122.fiscal_calendar import explicit_ends
from src.event_alpha_v122.numeric import extract_estimate, midpoint, resolve_unit, scale_revenue
from src.event_alpha_v122.table_parser import extract_table_observations
from src.event_alpha_v123.currency import filing_currency, resolve_currency
from src.event_alpha_v123.fiscal_evidence import infer_fixed_calendar
from src.event_alpha_v123.metric_spans import sentence_regions
from src.event_alpha_v123.provenance import PARSER_VERSION, evidence_id, prediction_id

SENTENCE = re.compile(r"(?<=[.:;])\s+")
FY = re.compile(r"\b(?:fiscal(?:\s+year)?|FY|full[\s-]?year)\s*(20\d{2})\b", re.I)
QUARTER = re.compile(r"\b(?:Q[1-4]|first|second|third|fourth)\s+quarter\b", re.I)
DILUTED = re.compile(r"\bdiluted\b", re.I)
BASIC = re.compile(r"\bbasic\b", re.I)
GAAP = re.compile(r"\bGAAP\b")
NON_GAAP = re.compile(r"\bnon[- ]gaap\b", re.I)
ADJUSTED = re.compile(r"\badjusted\b", re.I)


def _basis(text, metric):
    if metric != "EPS":
        return "NOT_APPLICABLE"
    if BASIC.search(text) and not DILUTED.search(text):
        return "BASIC"
    if NON_GAAP.search(text):
        return "NON_GAAP"
    if ADJUSTED.search(text):
        return "ADJUSTED"
    if GAAP.search(text):
        return "GAAP"
    return "UNSPECIFIED"


def _share(text, metric):
    if metric != "EPS":
        return "NOT_APPLICABLE"
    if BASIC.search(text) and not DILUTED.search(text):
        return "BASIC"
    if DILUTED.search(text):
        return "DILUTED"
    return "UNSPECIFIED"


def resolve_period(local, heading, document, acceptance, issuer_id, observations):
    asof = pd.to_datetime(acceptance, utc=True, errors="coerce")
    if pd.isna(asof):
        return {"status": "UNRESOLVED_FISCAL_PERIOD", "period_type": "UNRESOLVED", "fiscal_year": None, "period_end": None, "endpoint_source": "NONE"}
    blob = f"{heading} {local}"
    quarter = bool(QUARTER.search(blob))
    for source, text in (("LOCAL_EXPLICIT", local), ("HEADING_EXPLICIT", heading)):
        ends = explicit_ends(text or "")
        annual = [item for item in ends if item["period_type"] == "ANNUAL"]
        if not quarter and len({item["period_end"] for item in annual}) == 1:
            item = annual[0]
            return {"status": "RESOLVED", "period_type": "ANNUAL", "fiscal_year": item["fiscal_year"], "period_end": item["period_end"].isoformat(), "endpoint_source": source}
    if quarter:
        return {"status": "UNRESOLVED_FISCAL_PERIOD", "period_type": "QUARTERLY", "fiscal_year": None, "period_end": None, "endpoint_source": "NONE"}
    same = [item for item in explicit_ends(document or "") if item["period_type"] == "ANNUAL"]
    fy = FY.search(blob) or FY.search(document or "")
    if len({item["period_end"] for item in same}) == 1:
        item = same[0]
        year = int(fy.group(1)) if fy else item["fiscal_year"]
        return {"status": "RESOLVED", "period_type": "ANNUAL", "fiscal_year": year, "period_end": item["period_end"].isoformat(), "endpoint_source": "SAME_FILING"}
    if fy:
        end, reason = infer_fixed_calendar(issuer_id, int(fy.group(1)), asof.to_pydatetime(), observations or [])
        if end is not None:
            return {"status": "RESOLVED", "period_type": "ANNUAL", "fiscal_year": int(fy.group(1)), "period_end": end.isoformat(), "endpoint_source": reason}
        return {"status": "ANNUAL_FY_IDENTIFIED_DATE_UNRESOLVED", "period_type": "ANNUAL", "fiscal_year": int(fy.group(1)), "period_end": None, "endpoint_source": "NONE", "reason": reason}
    return {"status": "UNRESOLVED_FISCAL_PERIOD", "period_type": "UNRESOLVED", "fiscal_year": None, "period_end": None, "endpoint_source": "NONE"}


def _classify(role, metric, basis, share, period, reasons):
    if role == "PREVIOUS":
        return "RECONCILIATION_ONLY"
    if role == "WITHDRAWN":
        return "WITHDRAWAL"
    if role == "REAFFIRMED":
        return "REAFFIRMATION"
    if metric == "EPS" and (share != "DILUTED" or basis in {"BASIC", "UNSPECIFIED"}):
        return "AMBIGUOUS_GUIDANCE"
    if reasons:
        return "AMBIGUOUS_GUIDANCE"
    if period.get("status") == "RESOLVED" and period.get("period_type") == "ANNUAL" and role == "CURRENT":
        return "ACCEPTED_ANNUAL_FORECAST"
    return "AMBIGUOUS_GUIDANCE"


def build_record(meta, observation, document_text):
    local = observation["text"]
    heading = observation.get("heading") or ""
    prefix = observation.get("prefix") or ""
    metric = observation.get("metric") or "UNKNOWN"
    role = observation.get("role_hint") or "CURRENT"
    context = f"{prefix} {heading} {observation.get('row_label') or ''} {local}"
    decision = classify_region(text=local, heading=heading, caption=observation.get("caption") or "", column=observation.get("column") or "", row_label=observation.get("row_label") or "")
    if observation.get("role_hint") == "PREVIOUS":
        role = "PREVIOUS"
    elif decision.role in {"WITHDRAWN", "REAFFIRMED", "PREVIOUS"}:
        role = decision.role
    normalized = re.sub(r"\bbetween\s+(.+?)\s+and\s+", r"\1 to ", local, count=1, flags=re.I)
    estimate = extract_estimate(normalized)
    reasons = []
    low = high = mid = None
    unit = "NOT_APPLICABLE"
    if not estimate or estimate.get("reject"):
        reasons.append((estimate or {}).get("reject") or "UNRESOLVED_RANGE")
    else:
        if metric == "REVENUE":
            unit, unit_reason = resolve_unit(estimate.get("span"), local, observation.get("column") or "", observation.get("caption") or "", heading)
            if unit_reason:
                reasons.append(unit_reason)
            else:
                low = scale_revenue(estimate["low"], unit)
                high = scale_revenue(estimate["high"], unit)
        elif metric == "EPS":
            low, high = estimate.get("low"), estimate.get("high")
            unit = "USD_PER_SHARE"
        if estimate.get("estimate_type") in {"RANGE", "POINT"}:
            mid = midpoint(low, high)
        else:
            reasons.append("ONE_SIDED_OR_MISSING")
    currency, currency_reason, currency_scope = resolve_currency(
        local,
        " ".join([observation.get("column") or "", observation.get("caption") or "", observation.get("row_label") or ""]),
        heading,
        meta.get("filing_currency_text") or "",
        meta.get("prior_currency"),
    )
    if currency_reason:
        reasons.append(currency_reason)
    basis = _basis(context, metric)
    share = _share(context, metric)
    if metric == "EPS" and share != "DILUTED":
        reasons.append("PER_SHARE_BASIS_UNRESOLVED")
    if metric == "EPS" and basis in {"UNSPECIFIED", "BASIC"}:
        reasons.append("UNKNOWN_ACCOUNTING_BASIS")
    period = resolve_period(context, heading, document_text, meta.get("acceptance_timestamp"), meta.get("issuer_id"), meta.get("fiscal_observations") or [])
    if period.get("status") != "RESOLVED":
        reasons.append(period.get("status"))
    classification = _classify(role, metric, basis, share, period, reasons)
    locator = observation["locator"]
    doc_hash = meta.get("document_sha256") or ""
    eid = evidence_id(meta.get("cik", ""), meta.get("accession_number", ""), doc_hash, locator)
    prediction = {"metric": metric, "classification": classification, "low": None if low is None else str(low), "high": None if high is None else str(high), "period_end": period.get("period_end")}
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
        "source_excerpt": sanitize_text(local)[:400],
        "metric_span": observation.get("label") or "",
        "metric": metric,
        "accounting_basis": basis,
        "period_type": period.get("period_type"),
        "fiscal_year": period.get("fiscal_year"),
        "period_end": period.get("period_end"),
        "endpoint_source": period.get("endpoint_source"),
        "fiscal_status": period.get("status"),
        "currency": currency or "UNRESOLVED",
        "currency_scope": currency_scope,
        "unit": unit,
        "reporting_scope": "TOTAL_COMPANY",
        "per_share_basis": share,
        "metric_definition": basis if metric == "EPS" else "REVENUE",
        "guidance_role": role,
        "guidance_low": None if low is None else str(low),
        "guidance_high": None if high is None else str(high),
        "guidance_midpoint": None if mid is None else str(mid),
        "classification": classification,
        "ambiguity_reason": "|".join(str(r) for r in reasons if r),
        "admission_reason": decision.reason,
    }


def parse_guidance_html(html_text, meta):
    context = extract_document_context(html_text)
    document_text = context["document_text"]
    meta = dict(meta)
    meta["filing_currency_text"] = document_text if filing_currency(document_text) else ""
    records = []
    for paragraph in context["paragraphs"]:
        section = paragraph.get("section") or ""
        for sentence_index, sentence in enumerate(part.strip() for part in SENTENCE.split(paragraph["text"]) if part.strip()):
            decision = classify_region(text=sentence, heading=section)
            if not decision.eligible and decision.reason not in {"WITHDRAWAL"}:
                # Still allow a sentence with an explicit metric and forward verb.
                if not (decision.reason == "NO_FORWARD_EVIDENCE" and section):
                    if decision.reason != "PROSPECTIVE_REGION" and not decision.eligible:
                        continue
            for region in sentence_regions(sentence):
                observation = {
                    "text": region["local_text"],
                    "prefix": f"{region.get('prefix') or ''} {sentence}",
                    "metric": region["metric"],
                    "label": region["label"],
                    "heading": section,
                    "role_hint": region.get("role_hint") or "CURRENT",
                    "locator": f"{paragraph['locator']}/s:{sentence_index}/m:{region['metric_start']}/{region['metric']}",
                    "caption": "",
                    "column": "",
                    "row_label": "",
                }
                records.append(build_record(meta, observation, document_text))
    for table in context["tables"]:
        observations, _counts = extract_table_observations(table)
        for observation in observations:
            metric = "EPS" if re.search(r"\b(?:eps|earnings per share)\b", observation.get("row_label") or "", re.I) else "REVENUE" if re.search(r"revenue|sales", observation.get("row_label") or "", re.I) else "UNKNOWN"
            if metric == "UNKNOWN":
                continue
            observation = {**observation, "metric": metric, "prefix": observation.get("row_label") or "", "label": observation.get("row_label") or "", "role_hint": "PREVIOUS" if re.search(r"prior|previous", observation.get("column") or "", re.I) else "CURRENT"}
            records.append(build_record(meta, observation, document_text))
    return records
