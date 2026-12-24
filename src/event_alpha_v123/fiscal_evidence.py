"""Causal fiscal evidence from verified 10-K reporting endpoints."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
FACTS = ROOT / "outputs" / "event_v10" / "raw_xbrl_facts.parquet"
INDEX = ROOT / "outputs" / "event_v10" / "sec_filing_index.parquet"


@dataclass(frozen=True)
class FiscalEvidence:
    issuer_id: str
    fiscal_year: int
    period_end: date
    known_at: datetime
    accession: str
    annual: bool
    source: str


class FiscalEvidenceStore:
    def __init__(self):
        self.records = defaultdict(list)

    def add(self, evidence):
        if evidence.known_at.tzinfo is None:
            raise ValueError("Timezone required")
        self.records[evidence.issuer_id].append(evidence)

    def available(self, issuer_id, asof):
        if asof.tzinfo is None:
            raise ValueError("Timezone required")
        asof = asof.astimezone(timezone.utc)
        return [row for row in self.records.get(issuer_id, []) if row.known_at.astimezone(timezone.utc) < asof]


def annual_fact_candidates(facts):
    df = facts.copy()
    required = {"accession_number", "period_end", "known_at", "form"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Missing fiscal evidence columns: {missing}")
    df["known_at"] = pd.to_datetime(df["known_at"], utc=True, errors="coerce")
    df["period_end"] = pd.to_datetime(df["period_end"], utc=True, errors="coerce")
    df = df[df["form"].isin(["10-K", "10-K/A"]) & df["known_at"].notna() & df["period_end"].notna()].copy()
    df = df[df["period_end"] <= df["known_at"]].copy()
    if "period_start" in df.columns:
        start = pd.to_datetime(df["period_start"], utc=True, errors="coerce")
        duration = (df["period_end"] - start).dt.days + 1
        df = df[duration.between(350, 380)].copy()
    elif "dur_kind" in df.columns:
        df = df[df["dur_kind"].astype(str).str.fullmatch(r"annual|fy|year|yearly", case=False, na=False)].copy()
    else:
        return df.iloc[0:0].copy()
    return df


def _as_date(value):
    stamp = pd.to_datetime(value, utc=True, errors="coerce")
    if pd.isna(stamp):
        return None
    return stamp.date()


def build_verified_evidence(facts: pd.DataFrame, index: pd.DataFrame) -> tuple[list[FiscalEvidence], dict]:
    audit = {
        "raw_xbrl_observations": int(len(facts)),
        "annual_duration_candidates": 0,
        "verified_filing_period_observations": 0,
        "comparative_observations_excluded": 0,
        "unsupported_endpoints": 0,
        "amendment_observations": 0,
    }
    candidates = annual_fact_candidates(facts)
    audit["annual_duration_candidates"] = int(len(candidates))
    if index is None or index.empty or "report_date" not in index.columns:
        audit["unsupported_endpoints"] = int(candidates["accession_number"].nunique()) if not candidates.empty else 0
        return [], audit
    reports = index.drop_duplicates("accession_number").set_index("accession_number")["report_date"]
    verified = []
    seen = set()
    for row in candidates.itertuples(index=False):
        report = _as_date(reports.get(row.accession_number))
        end = row.period_end.date()
        if report is None:
            audit["unsupported_endpoints"] += 1
            continue
        if end != report:
            audit["comparative_observations_excluded"] += 1
            continue
        fy = getattr(row, "fiscal_year_reported", None)
        if pd.isna(fy):
            audit["unsupported_endpoints"] += 1
            continue
        known = row.known_at.to_pydatetime()
        if known.tzinfo is None:
            known = known.replace(tzinfo=timezone.utc)
        key = (str(row.issuer_id), str(row.accession_number), end.isoformat(), int(fy))
        if key in seen:
            continue
        seen.add(key)
        if str(row.form).endswith("/A"):
            audit["amendment_observations"] += 1
        verified.append(FiscalEvidence(str(row.issuer_id), int(fy), end, known, str(row.accession_number), True, "VERIFIED_10K_ENDPOINT"))
    audit["verified_filing_period_observations"] = len(verified)
    return verified, audit


def load_store(tickers: set[str] | None = None) -> tuple[FiscalEvidenceStore, dict]:
    if not FACTS.is_file() or not INDEX.is_file():
        return FiscalEvidenceStore(), {"status": "DATA_BLOCKED", "reason": "XBRL_OR_INDEX_MISSING"}
    facts = pd.read_parquet(FACTS)
    index = pd.read_parquet(INDEX)
    if tickers:
        facts = facts.loc[facts["ticker"].isin(tickers)]
        index = index.loc[index["ticker"].isin(tickers)] if "ticker" in index.columns else index
    evidence, audit = build_verified_evidence(facts, index)
    store = FiscalEvidenceStore()
    for item in evidence:
        store.add(item)
    by_issuer = defaultdict(list)
    for item in evidence:
        by_issuer[item.issuer_id].append(item)
    fixed = variable = usable = 0
    for issuer, rows in by_issuer.items():
        ends = {(row.fiscal_year, row.period_end) for row in rows}
        years = sorted({row.fiscal_year for row in rows})
        month_days = {(row.period_end.month, row.period_end.day) for row in rows}
        if len(years) >= 2 and len(month_days) == 1:
            fixed += 1
            usable += 1
        elif len(month_days) > 1:
            variable += 1
        elif len(years) >= 2:
            usable += 1
    audit.update({
        "issuers_with_usable_calendars": usable,
        "fixed_calendar_issuers": fixed,
        "variable_calendar_issuers": variable,
        "verified_issuers": len(by_issuer),
    })
    return store, audit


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
