"""Structured V12.1 guidance extraction."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from src.event_alpha_v121.document_context import extract_document_context, sanitize_text
from src.event_alpha_v121.fiscal_periods import resolve_period
from src.event_alpha_v121.provenance import PARSER_VERSION, evidence_id, prediction_id

UNIT_SCALE = {
    "thousand": Decimal("1000"),
    "thousands": Decimal("1000"),
    "million": Decimal("1000000"),
    "millions": Decimal("1000000"),
    "billion": Decimal("1000000000"),
    "billions": Decimal("1000000000"),
    "trillion": Decimal("1000000000000"),
    "trillions": Decimal("1000000000000"),
}

RANGE_RE = re.compile(
    r"(?P<lp>\()?\s*(?P<c1>\$|USD)?\s*(?P<n1>-?\d[\d,]*(?:\.\d+)?)\s*(?P<u1>billion|million|thousand|bn|mm)?\s*(?P<rp1>\))?"
    r"\s*(?:-|–|—|to|through)\s*"
    r"(?P<lp2>\()?\s*(?P<c2>\$|USD)?\s*(?P<n2>-?\d[\d,]*(?:\.\d+)?)\s*(?P<u2>billion|million|thousand|bn|mm)?\s*(?P<rp2>\))?",
    re.I,
)
UNIT_WORD = re.compile(r"\b(thousands?|millions?|billions?|trillions?)\b", re.I)
GUIDANCE_WORD = re.compile(r"\b(guidance|outlook|expects?|expected|forecast|anticipat\w*|raises?|raised|reaffirm\w*|withdraw\w*)\b", re.I)
REVENUE_WORD = re.compile(r"\b(revenues?|net sales|total sales)\b", re.I)
EPS_WORD = re.compile(r"\b(diluted earnings per share|diluted EPS|earnings per diluted share|earnings per share|EPS)\b", re.I)
PREVIOUS_WORD = re.compile(r"\b(previous|prior|earlier)\b", re.I)
CURRENT_WORD = re.compile(r"\b(current|updated|revised|raised|new)\b", re.I)
WITHDRAW_WORD = re.compile(r"\b(withdraws?|withdrew|withdrawn|suspends?|suspended)\b", re.I)
REAFFIRM_WORD = re.compile(r"\b(reaffirm\w*|reiterat\w*|maintain\w*)\b", re.I)
ACTUAL_WORD = re.compile(r"\b(reported|actual results|quarter ended|year ended results)\b", re.I)
CONSENSUS_WORD = re.compile(r"\b(consensus|analysts?|street estimate)\b", re.I)
SEGMENT_WORD = re.compile(r"\b(segment|division)\b", re.I)
GAAP_WORD = re.compile(r"\bGAAP\b")
ADJ_WORD = re.compile(r"\badjusted\b", re.I)
NON_GAAP_WORD = re.compile(r"\bnon[- ]gaap\b", re.I)
BASIC_WORD = re.compile(r"\bbasic\b", re.I)
DILUTED_WORD = re.compile(r"\bdiluted\b", re.I)
CURRENCY_WORD = re.compile(r"\b(USD|EUR|GBP|CAD|JPY)\b")


def parse_number(value):
    if value is None:
        return None
    text = (
        str(value)
        .strip()
        .replace(",", "")
        .replace("$", "")
        .replace("−", "-")
        .replace("\u00a0", "")
    )
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def normalize_revenue(value, unit):
    number = parse_number(value)
    scale = UNIT_SCALE.get(str(unit).strip().lower())
    if number is None or scale is None:
        return None
    return number * scale


def midpoint(low, high):
    if low is None or high is None or low > high:
        return None
    return (low + high) / Decimal("2")


def _canon_unit(word: str | None) -> str | None:
    if not word:
        return None
    text = word.lower()
    mapping = {"bn": "billion", "mm": "million"}
    text = mapping.get(text, text)
    if text.endswith("s"):
        text = text[:-1]
    return text if text in {"thousand", "million", "billion", "trillion"} else None


def _units_in(text: str) -> list[str]:
    found = []
    for match in UNIT_WORD.finditer(text or ""):
        unit = _canon_unit(match.group(1))
        if unit and unit not in found:
            found.append(unit)
    return found


def resolve_revenue_unit(explicit, cell, column, caption, heading):
    layers = [
        _units_in(explicit or ""),
        _units_in(cell or ""),
        _units_in(column or ""),
        _units_in(caption or ""),
        _units_in(heading or ""),
    ]
    chosen = None
    for layer in layers:
        if len(layer) > 1:
            return None, "CONFLICTING_REVENUE_UNIT"
        if len(layer) == 1:
            if chosen and chosen != layer[0]:
                return None, "CONFLICTING_REVENUE_UNIT"
            if chosen is None:
                chosen = layer[0]
                # Continue checking later layers only for conflict; precedence keeps the first.
                # Still scan remaining layers for conflicts.
    # Re-scan remaining evidence for conflicts against the chosen unit.
    if chosen:
        for layer in layers:
            if layer and layer != [chosen]:
                return None, "CONFLICTING_REVENUE_UNIT"
        return chosen, ""
    return None, "MISSING_REVENUE_UNIT"


def accounting_basis(text: str) -> str:
    blob = text or ""
    if BASIC_WORD.search(blob) and not DILUTED_WORD.search(blob):
        return "BASIC"
    if NON_GAAP_WORD.search(blob):
        return "NON_GAAP"
    if ADJ_WORD.search(blob):
        return "ADJUSTED"
    if GAAP_WORD.search(blob):
        return "GAAP"
    return "UNSPECIFIED"


def per_share_basis(text: str, metric: str) -> str:
    if metric != "EPS":
        return "NOT_APPLICABLE"
    if BASIC_WORD.search(text or "") and not DILUTED_WORD.search(text or ""):
        return "BASIC"
    if DILUTED_WORD.search(text or ""):
        return "DILUTED"
    return "UNSPECIFIED"


def guidance_role(text: str, column: str = "") -> str:
    blob = f"{column} {text}"
    if WITHDRAW_WORD.search(blob):
        return "WITHDRAWN"
    if CONSENSUS_WORD.search(blob):
        return "CONSENSUS"
    if PREVIOUS_WORD.search(column) or (PREVIOUS_WORD.search(text) and not CURRENT_WORD.search(column)):
        return "PREVIOUS"
    if ACTUAL_WORD.search(blob) and not GUIDANCE_WORD.search(blob):
        return "ACTUAL"
    if REAFFIRM_WORD.search(blob):
        return "REAFFIRMED"
    if GUIDANCE_WORD.search(blob) or CURRENT_WORD.search(column):
        return "CURRENT"
    return "UNRESOLVED"


def _signed(number_text, left_paren, right_paren):
    raw = number_text
    if left_paren and right_paren:
        raw = f"({number_text})"
    return parse_number(raw)


def _range_from_text(text: str):
    match = RANGE_RE.search(text or "")
    if not match:
        return None
    low = _signed(match.group("n1"), match.group("lp"), match.group("rp1"))
    high = _signed(match.group("n2"), match.group("lp2"), match.group("rp2"))
    if low is not None and high is not None and low > high and low < 0 and high < 0:
        low, high = high, low
    unit = _canon_unit(match.group("u1")) or _canon_unit(match.group("u2"))
    if match.group("u1") and match.group("u2") and _canon_unit(match.group("u1")) != _canon_unit(match.group("u2")):
        return {"conflict": True}
    return {
        "low": low,
        "high": high,
        "unit": unit,
        "dollar": bool(match.group("c1") or match.group("c2")),
        "span": match.group(0),
    }


def _currency(text: str, dollar: bool) -> tuple[str, str]:
    found = CURRENCY_WORD.findall(text or "")
    codes = []
    for item in found:
        if item.upper() not in codes:
            codes.append(item.upper())
    if len(codes) > 1:
        return "", "AMBIGUOUS_CURRENCY"
    if len(codes) == 1:
        return codes[0], ""
    if dollar and not re.search(r"\b(euro|yen|sterling|CAD|foreign currency)\b", text or "", re.I):
        # Dollar symbol alone is not enough when the document mentions another currency.
        if re.search(r"\b(EUR|GBP|CAD|JPY|€|£|¥)\b", text or ""):
            return "", "AMBIGUOUS_CURRENCY"
        return "USD", ""
    return "", "MISSING_CURRENCY"


def _metric(text: str) -> str:
    if EPS_WORD.search(text or ""):
        return "EPS"
    if REVENUE_WORD.search(text or ""):
        return "REVENUE"
    return "UNKNOWN"


def _record(meta, locator, excerpt, fields):
    doc_hash = meta.get("document_sha256") or meta.get("source_hash") or ""
    eid = evidence_id(meta.get("cik", ""), meta.get("accession_number", ""), doc_hash, locator)
    prediction = {
        "metric": fields["metric"],
        "accounting_basis": fields["accounting_basis"],
        "period_type": fields["period_type"],
        "fiscal_year": fields["fiscal_year"],
        "period_end": fields["period_end"],
        "currency": fields["currency"],
        "unit": fields["unit"],
        "reporting_scope": fields["reporting_scope"],
        "per_share_basis": fields["per_share_basis"],
        "metric_definition": fields["metric_definition"],
        "guidance_role": fields["guidance_role"],
        "guidance_low": None if fields["guidance_low"] is None else str(fields["guidance_low"]),
        "guidance_high": None if fields["guidance_high"] is None else str(fields["guidance_high"]),
        "guidance_midpoint": None if fields["guidance_midpoint"] is None else str(fields["guidance_midpoint"]),
    }
    fields = dict(fields)
    fields.update(
        {
            "evidence_id": eid,
            "prediction_id": prediction_id(eid, prediction),
            "parser_version": PARSER_VERSION,
            "issuer_id": meta.get("issuer_id", ""),
            "ticker": meta.get("ticker", ""),
            "cik": str(meta.get("cik", "")).zfill(10),
            "accession_number": meta.get("accession_number", ""),
            "acceptance_timestamp": meta.get("acceptance_timestamp", ""),
            "known_at": meta.get("known_at") or meta.get("acceptance_timestamp", ""),
            "source_locator": locator,
            "source_excerpt": sanitize_text(excerpt)[:500],
            "document_sha256": doc_hash,
        }
    )
    return fields


def _build_candidate(meta, locator, text, document_text, column="", row_label="", caption="", heading="", table_unit="", context_text=""):
    local = " ".join(part for part in [heading, caption, column, row_label, text] if part)
    context = " ".join(part for part in [local, context_text] if part)
    metric = _metric(context)
    role = guidance_role(local, column)
    if metric == "UNKNOWN" and role != "WITHDRAWN":
        return None
    if SEGMENT_WORD.search(row_label or "") and not re.search(r"\b(total|consolidated|company)\b", row_label or "", re.I):
        return None
    if role in {"ACTUAL", "CONSENSUS", "HISTORICAL"}:
        return None
    parsed = _range_from_text(text) or _range_from_text(context)
    reasons = []
    low = high = mid = None
    unit = "NOT_APPLICABLE"
    if role == "WITHDRAWN":
        metric = metric if metric != "UNKNOWN" else "UNKNOWN"
    elif parsed is None or parsed.get("conflict"):
        reasons.append("UNRESOLVED_RANGE")
    else:
        if metric == "REVENUE":
            unit, unit_reason = resolve_revenue_unit(parsed.get("span"), text, column or table_unit, caption, heading)
            if unit_reason:
                reasons.append(unit_reason)
            else:
                low = normalize_revenue(parsed["low"], unit)
                high = normalize_revenue(parsed["high"], unit)
        elif metric == "EPS":
            # Never scale EPS by a revenue unit.
            low = parsed["low"]
            high = parsed["high"]
            unit = "USD_PER_SHARE"
        mid = midpoint(low, high)
        if mid is None:
            reasons.append("UNRESOLVED_RANGE")
    currency, currency_reason = _currency(context, bool(parsed and parsed.get("dollar")))
    if currency_reason and role != "WITHDRAWN":
        reasons.append(currency_reason)
    basis = accounting_basis(context) if metric == "EPS" else "NOT_APPLICABLE"
    share = per_share_basis(context, metric)
    if metric == "EPS" and basis in {"UNSPECIFIED", "BASIC"}:
        reasons.append("UNKNOWN_ACCOUNTING_BASIS")
    if metric == "EPS" and share != "DILUTED":
        reasons.append("PER_SHARE_BASIS_UNRESOLVED")
    period = resolve_period(
        context,
        document_text,
        meta.get("acceptance_timestamp"),
        prior_evidence=meta.get("prior_fiscal_evidence"),
    )
    if period.get("status") != "RESOLVED":
        reasons.append("UNRESOLVED_FISCAL_PERIOD")
    scope = "SEGMENT" if SEGMENT_WORD.search(context) else "TOTAL_COMPANY"
    if scope != "TOTAL_COMPANY":
        reasons.append("NON_CONSOLIDATED_SCOPE")
    confidence = "HIGH_CONFIDENCE" if not reasons and role in {"CURRENT", "REAFFIRMED", "WITHDRAWN"} else "AMBIGUOUS"
    if role == "PREVIOUS":
        confidence = "RECONCILIATION_ONLY"
    definition = basis if metric == "EPS" else "REVENUE"
    return _record(
        meta,
        locator,
        text,
        {
            "metric": metric,
            "accounting_basis": basis,
            "period_type": period.get("period_type") or "UNRESOLVED",
            "fiscal_year": period.get("fiscal_year"),
            "period_end": period.get("period_end"),
            "currency": currency or "UNRESOLVED",
            "unit": unit if metric == "REVENUE" else unit,
            "reporting_scope": scope,
            "per_share_basis": share,
            "metric_definition": definition,
            "guidance_role": role,
            "guidance_low": low,
            "guidance_high": high,
            "guidance_midpoint": mid,
            "confidence_class": confidence,
            "ambiguity_reason": "|".join(reasons),
        },
    )


def parse_guidance_html(html_text: str | bytes, meta: dict) -> list[dict]:
    if isinstance(html_text, bytes):
        html_text = html_text.decode("utf-8", errors="replace")
    context = extract_document_context(html_text)
    document_text = sanitize_text(re.sub(r"<[^>]+>", " ", html_text))
    records = []
    for paragraph in context["paragraphs"]:
        text = paragraph["text"]
        if not (GUIDANCE_WORD.search(text) or WITHDRAW_WORD.search(text) or REVENUE_WORD.search(text) or EPS_WORD.search(text)):
            continue
        # Split a sentence that states current guidance and prior guidance.
        parts = re.split(r"\b(?:compared to|compared with|versus|vs\.?)\b", text, flags=re.I)
        for index, part in enumerate(parts):
            role_hint = "PREVIOUS" if index else ""
            candidate = _build_candidate(
                meta,
                f"{paragraph['locator']}/part:{index}",
                part if not role_hint else f"previous {part}",
                document_text,
                heading=paragraph.get("heading", ""),
                context_text=text,
            )
            if candidate:
                records.append(candidate)
    for table in context["tables"]:
        headings = table["column_headings"]
        for cell in table["cells"]:
            if cell["header"]:
                continue
            text = cell["text"]
            if not text or not re.search(r"\d", text):
                continue
            candidate = _build_candidate(
                meta,
                cell["locator"],
                text,
                document_text,
                column=cell["column_heading"],
                row_label=cell["row_label"],
                caption=cell["caption"],
                heading=cell["heading"],
                table_unit=cell["table_unit"] or table["unit"],
            )
            if candidate:
                # Preserve neighboring structure for review without flattening the numeric assignment.
                candidate["column_heading"] = cell["column_heading"]
                candidate["row_label"] = cell["row_label"]
                candidate["table_caption"] = cell["caption"]
                candidate["neighbor_rows"] = " || ".join(cell["neighbor_rows"])
                records.append(candidate)
    return records
