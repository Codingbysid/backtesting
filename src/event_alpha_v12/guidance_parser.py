"""Conservative deterministic SEC 8-K Item 2.02 management guidance parser."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from src.event_alpha_v12.config import PARSER_VERSION
from src.event_alpha_v12.text_normalization import extract_document_blocks, normalize_text

# Core semantic regex patterns (starter patterns preserved and extended conservatively).
GUIDANCE_CONTEXT = re.compile(
    r"\b(?:guidance|outlook|expects?|expected|expecting|"
    r"anticipates?|projects?|projected|forecasts?|forecasted|"
    r"estimates?|reaffirms?|reaffirmed|reiterates?|reiterated|"
    r"raises?|raised|lowers?|lowered|updates?|updated|revises?|revised|"
    r"narrows?|narrowed|initiates?|initiated|provides?|provided|targets?)\b",
    re.I,
)

REVENUE_CONTEXT = re.compile(
    r"\b(?:revenues?|net sales|total sales|total revenues?|net revenues?)\b",
    re.I,
)

EPS_CONTEXT = re.compile(
    r"\b(?:diluted earnings per share|diluted EPS|earnings per diluted share|"
    r"diluted net income per share|earnings per share|EPS)\b",
    re.I,
)

OP_MARGIN_CONTEXT = re.compile(r"\b(?:operating margin|adjusted operating margin)\b", re.I)
CAPEX_CONTEXT = re.compile(r"\b(?:capital expenditures?|capex|property and equipment additions)\b", re.I)

ADJUSTED_CONTEXT = re.compile(
    r"\b(?:adjusted|non[- ]?gaap|normalized|core earnings|excluding special items|adjusted diluted)\b",
    re.I,
)

GAAP_CONTEXT = re.compile(r"\bGAAP\b", re.I)

WITHDRAWAL_CONTEXT = re.compile(
    r"\b(?:withdraws?|withdrew|withdrawn|suspends?|suspended|"
    r"rescinds?|rescinded|no longer providing|not providing guidance|"
    r"discontinues? guidance)\b",
    re.I,
)

REAFFIRM_CONTEXT = re.compile(
    r"\b(?:reaffirms?|reaffirmed|reiterates?|reiterated|maintains?|maintained|unchanged)\b",
    re.I,
)

RAISE_CONTEXT = re.compile(r"\b(?:raises?|raised|increases?|increased|lifts?|lifted|boosts?|boosted)\b", re.I)
LOWER_CONTEXT = re.compile(r"\b(?:lowers?|lowered|reduces?|reduced|cuts?|cut|trims?|trimmed)\b", re.I)
UPDATE_CONTEXT = re.compile(r"\b(?:updates?|updated|revises?|revised|narrows?|narrowed)\b", re.I)

CONSTANT_CURRENCY = re.compile(
    r"\b(?:constant[- ]currency|currency[- ]neutral|excluding foreign exchange|ex[- ]?fx|cc basis)\b",
    re.I,
)

PRIOR_GUIDANCE_CONTEXT = re.compile(
    r"\b(?:previously|prior guidance|prior outlook|previous guidance|previous outlook|"
    r"prior range|previous range|prior estimate|from prior|compared to prior|"
    r"prior expectation|previously expected|earlier guidance|prior forecast|"
    r"compared with prior|versus prior|vs\.?\s+prior)\b",
    re.I,
)

ACTUAL_RESULT_CONTEXT = re.compile(
    r"\b(?:reported|achieved|delivered|generated|posted|recorded|"
    r"totaled|amounted to|was\s+\$|were\s+\$|actual results?|results for the|"
    r"revenue increased|revenue decreased|sales increased|sales decreased|"
    r"net income was|diluted eps was|eps was|compared to\s+\$|for the prior[- ]year|"
    r"year ended|three months ended|six months ended|nine months ended|"
    r"twelve months ended|quarter ended)\b",
    re.I,
)

FORWARD_SAFE_HARBOR = re.compile(
    r"\b(?:private securities litigation reform act|safe harbor|forward[- ]looking statements?|"
    r"cautionary statement|risk factors?|actual results may differ materially|"
    r"undertake no obligation to update|words such as|anticipate.{0,40}believe.{0,40}estimate)\b",
    re.I,
)

DIVIDEND_OR_PRICE_CONTEXT = re.compile(
    r"\b(?:dividend|repurchase|buyback|share price|stock price|closing price|"
    r"offering price|exercise price|strike price|per share dividend|quarterly dividend)\b",
    re.I,
)

DISCONTINUED_OPS_CONTEXT = re.compile(r"\bdiscontinued operations?\b", re.I)
CONTINUING_OPS_CONTEXT = re.compile(r"\bcontinuing operations?\b", re.I)

RANGE_PATTERN = re.compile(
    r"(?<![\w.])"
    r"(?P<neg1>\()?\s*(?P<cur1>\$|USD\s*)?\s*"
    r"(?P<low>\d[\d,]*(?:\.\d+)?)"
    r"\s*(?P<unit1>billion|million|thousand|bn|mm|b|m)?"
    r"\s*(?P<close1>\))?"
    r"\s*(?:-|to|through|and)\s*"
    r"(?P<neg2>\()?\s*(?P<cur2>\$|USD\s*)?\s*"
    r"(?P<high>\d[\d,]*(?:\.\d+)?)"
    r"\s*(?P<unit2>billion|million|thousand|bn|mm|b|m)?"
    r"\s*(?P<close2>\))?"
    r"(?!(?:\.\d|\w))",
    re.I,
)

POINT_GUIDANCE_PATTERN = re.compile(
    r"(?:approximately|about|roughly|around|of)\s+(?P<cur>\$|USD\s*)?"
    r"(?P<val>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>billion|million|thousand|bn|mm|b|m)?(?!(?:\.\d|\w))",
    re.I,
)

UNIT_FACTORS = {
    "billion": Decimal("1000000000"),
    "bn": Decimal("1000000000"),
    "b": Decimal("1000000000"),
    "million": Decimal("1000000"),
    "mm": Decimal("1000000"),
    "m": Decimal("1000000"),
    "thousand": Decimal("1000"),
}

UNIT_CANON = {
    "billion": "BILLION",
    "bn": "BILLION",
    "b": "BILLION",
    "million": "MILLION",
    "mm": "MILLION",
    "m": "MILLION",
    "thousand": "THOUSAND",
}

ANNUAL_RE = re.compile(
    r"\b(?:full[- ]?year|fiscal\s+year|fiscal\s+(?P<fy1>20\d{2})|fy\s*(?P<fy2>20\d{2}|\d{2})|"
    r"annual|full\s+fiscal|for\s+(?P<cy>20\d{2})\b(?!\s*-))",
    re.I,
)
QUARTER_RE = re.compile(
    r"\b(?:(?P<q1>first|second|third|fourth|q1|q2|q3|q4|1st|2nd|3rd|4th)\s*"
    r"(?:quarter|qtr)?(?:\s+(?:of\s+)?(?:fiscal\s+|fy\s*)?(?P<qy>20\d{2}|\d{2}))?|"
    r"next\s+quarter|upcoming\s+quarter)\b",
    re.I,
)
Q_MAP = {
    "first": 1, "1st": 1, "q1": 1,
    "second": 2, "2nd": 2, "q2": 2,
    "third": 3, "3rd": 3, "q3": 3,
    "fourth": 4, "4th": 4, "q4": 4,
}
YEAR_TOKEN_RE = re.compile(r"\b(?:fy|fiscal\s+(?:year\s+)?)?(20\d{2})\b", re.I)
FY_SHORT_RE = re.compile(r"\bfy\s*(\d{2})\b", re.I)

RECORD_COLUMNS = [
    "issuer_id", "ticker", "cik", "accession_number", "acceptance_timestamp",
    "known_at", "source_document", "source_hash", "block_id",
    "source_excerpt_reference", "metric", "accounting_basis", "currency",
    "unit", "reporting_scope", "fiscal_year", "fiscal_quarter", "period_type",
    "period_end", "guidance_low", "guidance_high", "guidance_midpoint",
    "guidance_action", "confidence_class", "ambiguity_reason", "parser_version",
]

SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def parse_decimal(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


def _norm_year(token: str | None) -> int | None:
    if not token:
        return None
    t = token.strip()
    if len(t) == 2 and t.isdigit():
        return 2000 + int(t)
    if len(t) == 4 and t.isdigit():
        y = int(t)
        if 2010 <= y <= 2035:
            return y
    return None


def _looks_like_date_range(low: Decimal, high: Decimal, unit: str, context: str, matched: str) -> bool:
    if not unit and 1990 <= low <= 2040 and 1990 <= high <= 2040:
        if low == int(low) and high == int(high) and "$" not in matched and "USD" not in matched.upper():
            return True
    if re.search(r"\b(?:months?|weeks?|days?|quarters?|years?)\b", matched, re.I):
        return True
    if re.search(r"^\s*(?:days?|weeks?|months?|years?|basis points?|bps|percent|%|times|x|store|stores|locations?)\b", context, re.I):
        return True
    return False


def candidate_numeric_ranges(text: str) -> list[dict[str, Any]]:
    """Generate candidate numeric range dicts from normalized text."""
    text = normalize_text(text)
    results: list[dict[str, Any]] = []

    for match in RANGE_PATTERN.finditer(text):
        low = parse_decimal(match.group("low"))
        high = parse_decimal(match.group("high"))
        if low is None or high is None:
            continue

        is_neg1 = bool(match.group("neg1") and match.group("close1"))
        is_neg2 = bool(match.group("neg2") and match.group("close2"))
        if is_neg1:
            low = -low
        if is_neg2:
            high = -high

        unit1 = (match.group("unit1") or "").lower()
        unit2 = (match.group("unit2") or "").lower()
        if unit1 and unit2 and UNIT_CANON.get(unit1, unit1) != UNIT_CANON.get(unit2, unit2):
            continue
        unit = unit2 or unit1

        start, end = match.span()
        post_tail = text[end:min(len(text), end + 16)]
        if "%" in text[start:min(end + 3, len(text))] or re.match(r"^\s*%", post_tail):
            continue
        if re.match(r"^\s*(?:bps|basis points?)\b", post_tail, re.I):
            continue

        matched_str = match.group(0)
        if _looks_like_date_range(low, high, unit, post_tail, matched_str):
            continue

        if low > high:
            continue

        has_currency = bool(match.group("cur1") or match.group("cur2"))
        currency = "USD" if has_currency else "UNKNOWN"
        factor = UNIT_FACTORS.get(unit, Decimal("1"))
        context = text[max(0, start - 140):min(len(text), end + 140)]

        results.append({
            "raw_low": str(low),
            "raw_high": str(high),
            "low": float(low * factor),
            "high": float(high * factor),
            "unit": unit,
            "unit_canon": UNIT_CANON.get(unit, "RAW" if not unit else unit.upper()),
            "currency": currency,
            "context": context,
            "start": start,
            "end": end,
            "has_neg_paren": is_neg1 or is_neg2,
        })

    return results


def classify_guidance_basis(text: str) -> str:
    """Never infer unlabeled EPS is GAAP."""
    text = normalize_text(text)
    has_adj = bool(ADJUSTED_CONTEXT.search(text))
    has_gaap = bool(GAAP_CONTEXT.search(text))
    if has_adj and has_gaap:
        # Distinguish "GAAP EPS ... vs adjusted" conservatively -> ambiguous if same clause
        return "MIXED"
    if has_adj:
        return "ADJUSTED"
    if has_gaap:
        return "GAAP"
    return "UNKNOWN"


def classify_reporting_scope(text: str) -> str:
    t = normalize_text(text)
    if CONSTANT_CURRENCY.search(t):
        return "CONSTANT_CURRENCY"
    if CONTINUING_OPS_CONTEXT.search(t):
        return "CONTINUING_OPS"
    if DISCONTINUED_OPS_CONTEXT.search(t):
        return "DISCONTINUED_OPS"
    return "TOTAL_COMPANY"


def classify_period(text: str, heading: str = "", default_year: int | None = None) -> tuple[str, int | None, int | None, str | None]:
    """Classify (period_type, fiscal_year, fiscal_quarter, period_end) conservatively."""
    combined = f"{heading} {text}"
    t = normalize_text(text)
    # Check quarter first ONLY on the immediate text/sentence to avoid annual heading leak,
    # unless the text itself explicitly says full year/fiscal year.
    has_annual_txt = bool(re.search(r"\b(?:full[- ]?year|fiscal\s+year|fy\s*\d{2,4}|annual|full\s+fiscal)\b", t, re.I))
    qm = QUARTER_RE.search(t)
    if qm and not has_annual_txt:
        q_raw = (qm.group("q1") or "").lower()
        fq = Q_MAP.get(q_raw)
        fy = _norm_year(qm.group("qy"))
        if fy is None:
            ym = YEAR_TOKEN_RE.search(combined)
            fy = _norm_year(ym.group(1)) if ym else default_year
        if fq is not None and fy is not None:
            q_end = {1: f"{fy}-03-31", 2: f"{fy}-06-30", 3: f"{fy}-09-30", 4: f"{fy}-12-31"}[fq]
            return "QUARTERLY", fy, fq, q_end
        return "QUARTERLY", fy, fq, None

    if has_annual_txt or re.search(r"\b(?:full[- ]?year|fiscal\s+year|fy\s*\d{2,4}|annual)\b", heading, re.I):
        fy = None
        m_fy = FY_SHORT_RE.search(t) or FY_SHORT_RE.search(heading)
        if m_fy:
            fy = _norm_year(m_fy.group(1))
        if fy is None:
            years = [_norm_year(m.group(1)) for m in YEAR_TOKEN_RE.finditer(t)]
            years = [y for y in years if y is not None]
            if not years:
                years = [_norm_year(m.group(1)) for m in YEAR_TOKEN_RE.finditer(heading)]
                years = [y for y in years if y is not None]
            if years:
                # Choose most forward-looking plausible year
                if default_year is not None:
                    fwd = [y for y in years if default_year <= y <= default_year + 2]
                    fy = fwd[0] if fwd else years[0]
                else:
                    fy = years[0]
        if fy is None:
            return "ANNUAL", None, None, None
        return "ANNUAL", fy, None, f"{fy}-12-31"

    return "UNKNOWN", None, None, None


def classify_metric(text: str, heading: str = "") -> str:
    """Identify revenue, EPS, operating margin, or capex conservatively."""
    t = normalize_text(text)
    h = normalize_text(heading)
    if EPS_CONTEXT.search(t):
        return "EPS"
    if REVENUE_CONTEXT.search(t):
        return "REVENUE"
    if OP_MARGIN_CONTEXT.search(t):
        return "OPERATING_MARGIN"
    if CAPEX_CONTEXT.search(t):
        return "CAPEX"
    if EPS_CONTEXT.search(h) and not REVENUE_CONTEXT.search(h):
        return "EPS"
    if REVENUE_CONTEXT.search(h) and not EPS_CONTEXT.search(h):
        return "REVENUE"
    return "UNKNOWN"


def classify_action(text: str) -> str:
    t = normalize_text(text)
    if WITHDRAWAL_CONTEXT.search(t):
        return "WITHDRAWN"
    if REAFFIRM_CONTEXT.search(t):
        return "REAFFIRMED"
    if RAISE_CONTEXT.search(t) and not LOWER_CONTEXT.search(t):
        return "RAISED"
    if LOWER_CONTEXT.search(t) and not RAISE_CONTEXT.search(t):
        return "LOWERED"
    if UPDATE_CONTEXT.search(t):
        return "UPDATED"
    return "GUIDED"


def _is_prior_guidance_fragment(local_ctx: str, full_text: str, start: int) -> bool:
    """Reject ranges tied specifically to prior/previous guidance comparisons."""
    prefix = full_text[max(0, start - 55):start]
    if PRIOR_GUIDANCE_CONTEXT.search(prefix):
        return True
    if re.search(r"\b(?:from|vs\.?|versus|compared to|compared with)\s+(?:the\s+)?(?:prior|previous)\b", prefix, re.I):
        return True
    return False


def _is_actual_result_fragment(local_ctx: str, heading: str) -> bool:
    """Reject historical reported actuals when no forward guidance cue is present."""
    if re.search(r"\b(?:first|second|third|fourth|q[1-4]|full[- ]?year)\s+(?:20\d{2}\s+)?(?:results|highlights)\b", heading, re.I):
        if not GUIDANCE_CONTEXT.search(local_ctx):
            return True
    if ACTUAL_RESULT_CONTEXT.search(local_ctx) and not re.search(
        r"\b(?:guidance|outlook|expects?|anticipates?|projects?|forecasts?|reaffirms?|raises?|lowers?|updates?|revises?|initiates?)\b",
        local_ctx,
        re.I,
    ):
        return True
    if re.search(r"\b(?:was|were|totaled|reported|achieved)\s+(?:approximately\s+)?\$?\d", local_ctx, re.I):
        if not re.search(r"\b(?:guidance|outlook|expects?|anticipates?|projects?|forecasts?)\b", local_ctx, re.I):
            return True
    return False


def _has_growth_pct_near(text: str, start: int, end: int) -> bool:
    seg = text[max(0, start - 25):min(len(text), end + 25)]
    if re.search(r"\b(?:growth|grow|increase|decrease|decline)\s+of\s+\d+(?:\.\d+)?\s*%", seg, re.I):
        return True
    return False


def _make_record(
    meta: dict[str, Any],
    block_id: int,
    excerpt: str,
    metric: str,
    basis: str,
    currency: str,
    unit: str,
    scope: str,
    period_type: str,
    fy: int | None,
    fq: int | None,
    period_end: str | None,
    low: float | None,
    high: float | None,
    action: str,
    confidence: str,
    reason: str,
) -> dict[str, Any]:
    mid = None
    if low is not None and high is not None and low <= high:
        mid = 0.5 * (low + high)
    excerpt_ref = normalize_text(excerpt)[:240]
    return {
        "issuer_id": meta.get("issuer_id", ""),
        "ticker": meta.get("ticker", ""),
        "cik": meta.get("cik", ""),
        "accession_number": meta.get("accession_number", ""),
        "acceptance_timestamp": meta.get("acceptance_timestamp", ""),
        "known_at": meta.get("known_at", ""),
        "source_document": meta.get("source_document", ""),
        "source_hash": meta.get("source_hash", ""),
        "block_id": int(block_id),
        "source_excerpt_reference": excerpt_ref,
        "metric": metric,
        "accounting_basis": basis,
        "currency": currency,
        "unit": unit,
        "reporting_scope": scope,
        "fiscal_year": fy,
        "fiscal_quarter": fq,
        "period_type": period_type,
        "period_end": period_end,
        "guidance_low": low,
        "guidance_high": high,
        "guidance_midpoint": mid,
        "guidance_action": action,
        "confidence_class": confidence,
        "ambiguity_reason": reason,
        "parser_version": PARSER_VERSION,
    }


def _evaluate_candidate(
    meta: dict[str, Any],
    block_id: int,
    heading: str,
    text: str,
    cand: dict[str, Any],
    default_year: int | None,
) -> dict[str, Any] | None:
    ctx = cand["context"]
    combined_ctx = f"{heading} {ctx}"
    if FORWARD_SAFE_HARBOR.search(text):
        return None
    if DIVIDEND_OR_PRICE_CONTEXT.search(ctx):
        return None
    if _has_growth_pct_near(text, cand["start"], cand["end"]):
        return None
    if _is_prior_guidance_fragment(ctx, text, cand["start"]):
        return None
    if _is_actual_result_fragment(ctx, heading):
        return None
    if not (GUIDANCE_CONTEXT.search(text) or GUIDANCE_CONTEXT.search(heading)):
        return None

    # Use local window first for metric & basis so revenue and EPS in one sentence don't collide.
    metric = classify_metric(ctx, heading)
    if metric == "UNKNOWN":
        metric = classify_metric(text, heading)
    if metric == "UNKNOWN":
        return None

    if metric == "REVENUE" and not (cand["unit"] or cand["low"] >= 1e5):
        # Ambiguous revenue magnitude (e.g. "2.1 to 2.3" without billion/million unit)
        basis = "NOT_APPLICABLE"
        ptype, fy, fq, pend = classify_period(text, heading, default_year)
        return _make_record(
            meta, block_id, ctx, metric, basis, cand["currency"], "UNKNOWN",
            classify_reporting_scope(ctx), ptype, fy, fq, pend,
            cand["low"], cand["high"], classify_action(text),
            "AMBIGUOUS", "MISSING_REVENUE_UNIT",
        )

    if metric == "EPS":
        # Check magnitude sanity: EPS guidance shouldn't carry billion/million units
        if cand["unit_canon"] in {"BILLION", "MILLION", "THOUSAND"}:
            return None
        basis = classify_guidance_basis(ctx)
        if basis == "UNKNOWN":
            basis = classify_guidance_basis(heading)
    elif metric == "REVENUE":
        basis = "NOT_APPLICABLE"
    else:
        basis = classify_guidance_basis(ctx)

    scope = classify_reporting_scope(ctx)
    if scope == "TOTAL_COMPANY":
        scope = classify_reporting_scope(text)
    if scope == "DISCONTINUED_OPS":
        return None

    ptype, fy, fq, pend = classify_period(text, heading, default_year)
    if ptype == "UNKNOWN":
        ptype, fy, fq, pend = classify_period(heading, "", default_year)
    action = classify_action(text)

    # Strict conservative confidence classification.
    reasons: list[str] = []
    if cand["currency"] == "UNKNOWN":
        reasons.append("MISSING_CURRENCY")
    if metric == "EPS" and basis == "UNKNOWN":
        reasons.append("UNKNOWN_ACCOUNTING_BASIS")
    if metric == "EPS" and basis == "MIXED":
        reasons.append("MIXED_GAAP_ADJUSTED")
    if ptype == "UNKNOWN" or fy is None or pend is None:
        reasons.append("UNRESOLVED_FISCAL_PERIOD")
    if cand["has_neg_paren"]:
        reasons.append("NEGATIVE_PAREN_REVIEW")
    if metric == "EPS" and (abs(cand["low"]) > 200 or abs(cand["high"]) > 200):
        reasons.append("IMPLAUSIBLE_EPS_MAGNITUDE")

    if reasons:
        confidence = "AMBIGUOUS"
        reason = ";".join(reasons)
    else:
        # Never assign VERIFIED automatically without independent human/fixture verification.
        confidence = "HIGH_CONFIDENCE"
        reason = ""

    # Preserve primary metric naming distinction in output while keeping clean metric values.
    out_metric = metric
    return _make_record(
        meta, block_id, ctx, out_metric, basis, cand["currency"],
        cand["unit_canon"], scope, ptype, fy, fq, pend,
        cand["low"], cand["high"], action, confidence, reason,
    )


def _extract_from_statement(
    meta: dict[str, Any],
    block_id: int,
    heading: str,
    text: str,
    default_year: int | None,
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    norm = normalize_text(text)
    if not norm or len(norm) < 12:
        return records
    if FORWARD_SAFE_HARBOR.search(norm):
        return records

    # Withdrawal statement (no numeric range required)
    if WITHDRAWAL_CONTEXT.search(norm) and (GUIDANCE_CONTEXT.search(norm) or REVENUE_CONTEXT.search(norm) or EPS_CONTEXT.search(norm)):
        metric = classify_metric(norm, heading)
        if metric in {"REVENUE", "EPS", "UNKNOWN"}:
            basis = classify_guidance_basis(norm) if metric == "EPS" else ("NOT_APPLICABLE" if metric == "REVENUE" else "UNKNOWN")
            ptype, fy, fq, pend = classify_period(norm, heading, default_year)
            scope = classify_reporting_scope(norm)
            conf = "HIGH_CONFIDENCE" if (metric != "UNKNOWN" and pend is not None) else "AMBIGUOUS"
            reason = "" if conf == "HIGH_CONFIDENCE" else "WITHDRAWAL_INCOMPLETE_KEY"
            records.append(
                _make_record(
                    meta, block_id, norm, metric, basis, "UNKNOWN", "NONE",
                    scope, ptype, fy, fq, pend, None, None, "WITHDRAWN", conf, reason,
                )
            )
        return records

    cands = candidate_numeric_ranges(norm)
    for cand in cands:
        rec = _evaluate_candidate(meta, block_id, heading, norm, cand, default_year)
        if rec is not None:
            records.append(rec)

    return records


def parse_guidance_html(html: str | bytes, meta: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse an SEC 8-K Item 2.02 EX-99.1 HTML exhibit into structured guidance records."""
    blocks = extract_document_blocks(html)
    default_year: int | None = None
    acc_ts = str(meta.get("acceptance_timestamp") or meta.get("known_at") or "")
    ym = re.match(r"^(20\d{2})-", acc_ts)
    if ym:
        default_year = int(ym.group(1))

    records: list[dict[str, Any]] = []
    for blk in blocks:
        bid = int(blk["block_id"])
        heading = str(blk.get("heading", ""))
        if blk["kind"] == "table":
            t_heading = f"{heading} {blk.get('table_headers', '')}".strip()
            for line in blk.get("row_lines", []):
                records.extend(_extract_from_statement(meta, bid, t_heading, line, default_year))
        else:
            raw_text = str(blk.get("text", ""))
            for sent in SENTENCE_SPLIT_RE.split(raw_text):
                records.extend(_extract_from_statement(meta, bid, heading, sent, default_year))

    return records
