"""Causal fiscal-calendar resolution. No December default and no future filings."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

MONTHS = {name: i for i, name in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"],
    start=1,
)}
ENDED_RE = re.compile(
    r"\b(?:fiscal\s+)?(?P<kind>year|quarter)\s+end(?:ed|ing)\s+"
    r"(?P<month>January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+(?P<day>\d{1,2}),\s+(?P<year>\d{4})\b",
    re.I,
)
QUARTER_RE = re.compile(r"\b(?:Q(?P<q>[1-4])|(?P<name>first|second|third|fourth)\s+quarter)\b", re.I)
FY_RE = re.compile(r"\b(?:fiscal(?:\s+year)?|FY)\s*(?P<year>\d{4})\b", re.I)
HEADING_YEAR = re.compile(r"\b(?P<year>20\d{2})\b")
WEEK_RE = re.compile(r"\b(?:52|53)[- ]week\b", re.I)
ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class FiscalEvidence:
    issuer_id: str
    fiscal_year: int
    period_end: date
    known_at: datetime
    accession: str
    annual: bool


def parse_utc(value) -> datetime | None:
    if value is None or str(value).strip() in {"", "NaT", "None", "nan"}:
        return None
    stamp = pd.to_datetime(value, utc=True, errors="coerce")
    if pd.isna(stamp):
        return None
    return stamp.to_pydatetime()


def _iso(year, month, day):
    try:
        return date(year, month, day)
    except ValueError:
        return None


def explicit_ends(text: str) -> list[dict]:
    found = []
    for match in ENDED_RE.finditer(text or ""):
        end = _iso(int(match.group("year")), MONTHS[match.group("month").lower()], int(match.group("day")))
        if end:
            found.append({"period_end": end, "period_type": "ANNUAL" if match.group("kind").lower() == "year" else "QUARTERLY", "fiscal_year": end.year})
    return found


def infer_fixed_calendar(issuer_id, target_fy, asof, observations):
    valid = [x for x in observations if x.issuer_id == issuer_id and x.annual and x.known_at < asof and x.fiscal_year < target_fy]
    by_year = {}
    for item in valid:
        by_year.setdefault(item.fiscal_year, set()).add(item.period_end)
    if any(len(v) != 1 for v in by_year.values()):
        return None, "CONFLICTING_FISCAL_EVIDENCE"
    years = sorted(by_year)
    if len(years) < 2:
        return None, "INSUFFICIENT_CALENDAR_HISTORY"
    recent = years[-3:]
    if any(b - a != 1 for a, b in zip(recent, recent[1:])):
        return None, "NONCONSECUTIVE_HISTORY"
    dates = [next(iter(by_year[y])) for y in recent]
    month_days = {(d.month, d.day) for d in dates}
    if len(month_days) != 1:
        return None, "VARIABLE_YEAR_END"
    offsets = {d.year - y for y, d in zip(recent, dates)}
    if len(offsets) != 1:
        return None, "FISCAL_YEAR_LABEL_CONFLICT"
    if target_fy - recent[-1] > 1:
        return None, "STALE_FISCAL_CALENDAR"
    month, day = next(iter(month_days))
    offset = next(iter(offsets))
    try:
        end = date(target_fy + offset, month, day)
    except ValueError:
        return None, "INVALID_CALENDAR_DATE"
    return end, "INFERRED_FIXED_CALENDAR"


def load_pit_observations(ticker: str, issuer_id: str) -> list[FiscalEvidence]:
    path = ROOT / "outputs" / "event_v10" / "raw_xbrl_facts.parquet"
    if not path.is_file() or not ticker:
        return []
    facts = pd.read_parquet(path, columns=["ticker", "form", "period_end", "fiscal_year_reported", "known_at", "accession_number", "dur_kind"])
    rows = facts.loc[facts["ticker"].eq(ticker) & facts["form"].isin(["10-K", "10-K/A"]) & facts["dur_kind"].astype(str).str.contains("annual|FY|year", case=False, na=False)]
    if rows.empty:
        rows = facts.loc[facts["ticker"].eq(ticker) & facts["form"].isin(["10-K", "10-K/A"])]
    out = []
    seen = set()
    for row in rows.itertuples(index=False):
        known = parse_utc(row.known_at)
        end = pd.to_datetime(row.period_end, errors="coerce")
        fy = row.fiscal_year_reported
        if known is None or pd.isna(end) or pd.isna(fy):
            continue
        key = (int(fy), str(end.date()), row.accession_number)
        if key in seen:
            continue
        seen.add(key)
        out.append(FiscalEvidence(issuer_id, int(fy), end.date(), known, str(row.accession_number), True))
    return out


def resolve_period(local_text, heading_text, document_text, acceptance, issuer_id, observations, week_language=False):
    asof = parse_utc(acceptance)
    if asof is None:
        return {"status": "UNRESOLVED_FISCAL_PERIOD", "reason": "INVALID_TIMESTAMP", "period_type": "UNRESOLVED", "fiscal_year": None, "period_end": None, "endpoint_source": "NONE"}
    local = local_text or ""
    heading = heading_text or ""
    document = document_text or ""
    quarter = QUARTER_RE.search(local) or QUARTER_RE.search(heading)
    fy = FY_RE.search(local) or FY_RE.search(heading) or HEADING_YEAR.search(heading)

    for source, text in (("LOCAL_EXPLICIT", local), ("HEADING_EXPLICIT", heading)):
        ends = explicit_ends(text)
        if quarter:
            q_ends = [item for item in ends if item["period_type"] == "QUARTERLY"]
            if len({item["period_end"] for item in q_ends}) == 1:
                item = q_ends[0]
                return {"status": "RESOLVED", "period_type": "QUARTERLY", "fiscal_year": item["fiscal_year"], "period_end": item["period_end"].isoformat(), "endpoint_source": source}
        annual = [item for item in ends if item["period_type"] == "ANNUAL"]
        if len({item["period_end"] for item in annual}) == 1:
            item = annual[0]
            return {"status": "RESOLVED", "period_type": "ANNUAL", "fiscal_year": int(fy.group("year")) if fy else item["fiscal_year"], "period_end": item["period_end"].isoformat(), "endpoint_source": source}

    if quarter:
        return {"status": "UNRESOLVED_FISCAL_PERIOD", "reason": "QUARTER_END_NOT_EXPLICIT", "period_type": "QUARTERLY", "fiscal_year": int(fy.group("year")) if fy else None, "period_end": None, "endpoint_source": "NONE"}

    same = [item for item in explicit_ends(document) if item["period_type"] == "ANNUAL"]
    if fy and same:
        year = int(fy.group("year"))
        matched = [item for item in same if item["fiscal_year"] == year or item["period_end"].year == year]
        ends = {item["period_end"] for item in matched} or set()
        if len(ends) == 1:
            end = next(iter(ends))
            return {"status": "RESOLVED", "period_type": "ANNUAL", "fiscal_year": year, "period_end": end.isoformat(), "endpoint_source": "SAME_FILING"}
        # Same-filing definition may state the year-end month for the guided year only when the filing names that endpoint.
        if len({item["period_end"] for item in same}) == 1 and any(item["fiscal_year"] == year for item in same):
            end = same[0]["period_end"]
            return {"status": "RESOLVED", "period_type": "ANNUAL", "fiscal_year": year, "period_end": end.isoformat(), "endpoint_source": "SAME_FILING"}

    if not quarter and len({item["period_end"] for item in same}) == 1 and re.search(r"guidance|outlook|fiscal", f"{local} {heading}", re.I):
        end = same[0]["period_end"]
        return {"status": "RESOLVED", "period_type": "ANNUAL", "fiscal_year": int(fy.group("year")) if fy else end.year, "period_end": end.isoformat(), "endpoint_source": "SAME_FILING"}

    if fy and not week_language and not WEEK_RE.search(document):
        end, reason = infer_fixed_calendar(issuer_id, int(fy.group("year")), asof, observations or [])
        if end is not None:
            return {"status": "RESOLVED", "period_type": "ANNUAL", "fiscal_year": int(fy.group("year")), "period_end": end.isoformat(), "endpoint_source": reason}
        return {"status": "ANNUAL_FY_IDENTIFIED_DATE_UNRESOLVED", "reason": reason, "period_type": "ANNUAL", "fiscal_year": int(fy.group("year")), "period_end": None, "endpoint_source": "NONE"}

    if fy:
        return {"status": "ANNUAL_FY_IDENTIFIED_DATE_UNRESOLVED", "reason": "VARIABLE_OR_UNRESOLVED_CALENDAR", "period_type": "ANNUAL", "fiscal_year": int(fy.group("year")), "period_end": None, "endpoint_source": "NONE"}
    return {"status": "UNRESOLVED_FISCAL_PERIOD", "reason": "UNRESOLVED_FISCAL_PERIOD", "period_type": "UNRESOLVED", "fiscal_year": None, "period_end": None, "endpoint_source": "NONE"}
