"""Fiscal-period resolution from filing evidence available at acceptance."""

from __future__ import annotations

import re
from datetime import date

MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}

ENDED_RE = re.compile(
    r"\b(?:fiscal\s+)?(?:year|quarter)\s+end(?:ed|ing)\s+"
    r"(January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+(\d{1,2}),\s+(\d{4})\b",
    re.I,
)
FY_RE = re.compile(r"\b(?:fiscal(?:\s+year)?|FY)\s*(\d{4})\b", re.I)
FULL_YEAR_RE = re.compile(r"\b(?:full[- ]year|fiscal year|annual)\s+(\d{4})\b", re.I)
QUARTER_RE = re.compile(r"\b(?:Q([1-4])|first|second|third|fourth)\s+(?:quarter\s+)?(?:of\s+)?(?:fiscal\s+)?(\d{4})\b", re.I)
WEEK_RE = re.compile(r"\b(52|53)[- ]week\b", re.I)


def _iso(year: int, month: int, day: int) -> str | None:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def filing_fiscal_evidence(document_text: str) -> list[dict]:
    """Collect explicit period endings stated in this filing only."""
    found = []
    for match in ENDED_RE.finditer(document_text or ""):
        month = MONTHS[match.group(1).lower()]
        day = int(match.group(2))
        year = int(match.group(3))
        end = _iso(year, month, day)
        if end:
            found.append(
                {
                    "period_end": end,
                    "fiscal_year": year,
                    "period_type": "ANNUAL" if "year" in match.group(0).lower() else "QUARTERLY",
                    "week_year": bool(WEEK_RE.search(document_text[max(0, match.start() - 40) : match.end() + 40])),
                }
            )
    return found


def resolve_period(local_text: str, document_text: str, acceptance_timestamp: str | None, prior_evidence: list[dict] | None = None) -> dict:
    """Resolve a fiscal period without using later filings or unsupported calendar defaults."""
    if not acceptance_timestamp or str(acceptance_timestamp).strip() in {"", "NaT", "None", "nan"}:
        return {"status": "UNRESOLVED_FISCAL_PERIOD", "reason": "UNKNOWN_ACCEPTANCE"}
    text = local_text or ""
    evidence = filing_fiscal_evidence(document_text or "")
    # Prior evidence must come only from earlier filings of the same issuer.
    for item in prior_evidence or []:
        if item not in evidence:
            evidence.append(item)
    ended = ENDED_RE.search(text)
    if ended:
        month = MONTHS[ended.group(1).lower()]
        year = int(ended.group(3))
        end = _iso(year, month, int(ended.group(2)))
        period_type = "ANNUAL" if "year" in ended.group(0).lower() else "QUARTERLY"
        return {
            "status": "RESOLVED",
            "period_type": period_type,
            "fiscal_year": year,
            "period_end": end,
            "fiscal_quarter": None,
        }

    fy = FY_RE.search(text) or FULL_YEAR_RE.search(text)
    quarter = QUARTER_RE.search(text)
    # Same-filing year-end evidence can complete a named fiscal year.
    if fy and evidence:
        year = int(fy.group(1))
        annual = [item for item in evidence if item["period_type"] == "ANNUAL" and item["fiscal_year"] == year]
        if len({item["period_end"] for item in annual}) == 1:
            return {
                "status": "RESOLVED",
                "period_type": "ANNUAL",
                "fiscal_year": year,
                "period_end": annual[0]["period_end"],
                "fiscal_quarter": None,
            }
        # A filing may state the fiscal year-end month without repeating the guided year.
        months = {(item["period_end"][5:7], item["period_end"][8:10]) for item in evidence if item["period_type"] == "ANNUAL"}
        if len(months) == 1:
            month, day = next(iter(months))
            end = _iso(year, int(month), int(day))
            if end:
                return {
                    "status": "RESOLVED",
                    "period_type": "ANNUAL",
                    "fiscal_year": year,
                    "period_end": end,
                    "fiscal_quarter": None,
                }

    if quarter and evidence:
        year = int(quarter.group(2))
        q = quarter.group(1)
        return {
            "status": "UNRESOLVED_FISCAL_PERIOD",
            "reason": "QUARTER_END_NOT_EXPLICIT",
            "period_type": "QUARTERLY",
            "fiscal_year": year,
            "fiscal_quarter": int(q) if q else None,
            "period_end": None,
        }

    return {
        "status": "UNRESOLVED_FISCAL_PERIOD",
        "reason": "UNRESOLVED_FISCAL_PERIOD",
        "period_type": "ANNUAL" if fy else "UNRESOLVED",
        "fiscal_year": int(fy.group(1)) if fy else None,
        "period_end": None,
    }
