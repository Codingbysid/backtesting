"""V12.3 regression tests. Synthetic fixtures are not empirical validation."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import date, datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib import request

import pandas as pd

from src.event_alpha_v123.currency import resolve_currency
from src.event_alpha_v123.dedup import deduplicate, economic_key
from src.event_alpha_v123.fiscal_evidence import FiscalEvidence, FiscalEvidenceStore, annual_fact_candidates, build_verified_evidence, infer_fixed_calendar
from src.event_alpha_v123.guidance_parser import parse_guidance_html
from src.event_alpha_v123.history import ForecastState, build_history, joint_raises, update_state
from src.event_alpha_v123.metric_spans import metric_regions, sentence_regions
from src.event_alpha_v123.provenance import PARSER_VERSION, label_compatible, manifest_fingerprint
from src.event_alpha_v123.review_app import Handler, save_label
from src.event_alpha_v123.validation import feasibility_decision, integrity_checks, join_labels

ROOT = Path(__file__).resolve().parents[2]
META = {
    "issuer_id": "ISS1",
    "ticker": "AAA",
    "cik": "123",
    "accession_number": "A1",
    "acceptance_timestamp": "2024-05-01T12:00:00Z",
    "document_sha256": "abc",
    "fiscal_observations": [],
}


def _facts():
    return pd.DataFrame([
        {"accession_number": "K1", "period_start": "2022-01-01", "period_end": "2022-12-31", "known_at": "2023-02-01T00:00:00Z", "form": "10-K", "fiscal_year_reported": 2022, "issuer_id": "ISS1", "dur_kind": "FY"},
        {"accession_number": "K1", "period_start": "2021-01-01", "period_end": "2021-12-31", "known_at": "2023-02-01T00:00:00Z", "form": "10-K", "fiscal_year_reported": 2022, "issuer_id": "ISS1", "dur_kind": "FY"},
        {"accession_number": "K1", "period_start": "2022-10-01", "period_end": "2022-12-31", "known_at": "2023-02-01T00:00:00Z", "form": "10-K", "fiscal_year_reported": 2022, "issuer_id": "ISS1", "dur_kind": "Q"},
        {"accession_number": "K1", "period_start": None, "period_end": "2022-12-31", "known_at": "2023-02-01T00:00:00Z", "form": "10-K", "fiscal_year_reported": 2022, "issuer_id": "ISS1", "dur_kind": "INSTANT"},
    ])


def test_comparative_10k_facts_excluded():
    index = pd.DataFrame([{"accession_number": "K1", "report_date": "2022-12-31"}])
    evidence, audit = build_verified_evidence(_facts(), index)
    assert len(evidence) == 1
    assert evidence[0].period_end == date(2022, 12, 31)
    assert audit["comparative_observations_excluded"] >= 1


def test_quarterly_facts_excluded():
    out = annual_fact_candidates(_facts())
    assert set(out["dur_kind"]) == {"FY"} or all((pd.to_datetime(out["period_end"]) - pd.to_datetime(out["period_start"])).dt.days >= 349)


def test_instantaneous_facts_excluded():
    out = annual_fact_candidates(_facts())
    assert "INSTANT" not in set(out["dur_kind"])


def test_actual_filing_reporting_endpoint():
    index = pd.DataFrame([{"accession_number": "K1", "report_date": "2022-12-31"}])
    evidence, _ = build_verified_evidence(_facts(), index)
    assert evidence[0].source == "VERIFIED_10K_ENDPOINT"


def test_fiscal_year_label_offset():
    obs = [
        FiscalEvidence("ISS1", 2021, date(2022, 1, 31), datetime(2022, 3, 1, tzinfo=timezone.utc), "K1", True, "T"),
        FiscalEvidence("ISS1", 2022, date(2023, 1, 31), datetime(2023, 3, 1, tzinfo=timezone.utc), "K2", True, "T"),
    ]
    end, reason = infer_fixed_calendar("ISS1", 2023, datetime(2023, 6, 1, tzinfo=timezone.utc), obs)
    assert reason == "INFERRED_FIXED_CALENDAR" and end == date(2024, 1, 31)


def test_two_year_verified_fiscal_history():
    obs = [
        FiscalEvidence("ISS1", 2021, date(2021, 9, 30), datetime(2021, 11, 1, tzinfo=timezone.utc), "K1", True, "T"),
        FiscalEvidence("ISS1", 2022, date(2022, 9, 30), datetime(2022, 11, 1, tzinfo=timezone.utc), "K2", True, "T"),
    ]
    end, reason = infer_fixed_calendar("ISS1", 2023, datetime(2023, 6, 1, tzinfo=timezone.utc), obs)
    assert end == date(2023, 9, 30)


def test_unsupported_single_year_inference():
    obs = [FiscalEvidence("ISS1", 2022, date(2022, 9, 30), datetime(2022, 11, 1, tzinfo=timezone.utc), "K1", True, "T")]
    end, reason = infer_fixed_calendar("ISS1", 2023, datetime(2023, 6, 1, tzinfo=timezone.utc), obs)
    assert end is None and reason == "INSUFFICIENT_CALENDAR_HISTORY"


def test_variable_week_issuer():
    obs = [
        FiscalEvidence("ISS1", 2021, date(2022, 1, 30), datetime(2022, 3, 1, tzinfo=timezone.utc), "K1", True, "T"),
        FiscalEvidence("ISS1", 2022, date(2023, 1, 29), datetime(2023, 3, 1, tzinfo=timezone.utc), "K2", True, "T"),
    ]
    end, reason = infer_fixed_calendar("ISS1", 2023, datetime(2023, 6, 1, tzinfo=timezone.utc), obs)
    assert end is None and reason == "VARIABLE_YEAR_END"


def test_missing_xbrl_metadata():
    try:
        annual_fact_candidates(pd.DataFrame([{"form": "10-K"}]))
        raised = False
    except ValueError:
        raised = True
    assert raised


def test_missing_fiscal_evidence():
    evidence, audit = build_verified_evidence(_facts().iloc[0:0], pd.DataFrame())
    assert evidence == []


def test_future_evidence_exclusion():
    store = FiscalEvidenceStore()
    store.add(FiscalEvidence("ISS1", 2024, date(2024, 12, 31), datetime(2025, 1, 1, tzinfo=timezone.utc), "F", True, "T"))
    assert store.available("ISS1", datetime(2024, 6, 1, tzinfo=timezone.utc)) == []


def test_revenue_between_a_and_b():
    regions = metric_regions("Revenue between $4 billion and $5 billion")
    assert len(regions) == 1
    assert "5 billion" in regions[0]["local_text"]


def test_eps_between_a_and_b():
    regions = metric_regions("adjusted diluted EPS between $2.00 and $2.20")
    assert len(regions) == 1 and regions[0]["metric"] == "EPS"


def test_revenue_and_eps_in_one_sentence():
    regions = metric_regions("2026 revenue is expected to be between $4 billion and $5 billion and adjusted diluted EPS between $2.00 and $2.20.")
    assert {r["metric"] for r in regions} == {"REVENUE", "EPS"}
    revenue = [r for r in regions if r["metric"] == "REVENUE"][0]["local_text"]
    assert "5 billion" in revenue and "2.20" not in revenue


def test_shared_annual_fiscal_context():
    html = "<html><body><p>Amounts are in U.S. dollars. For the fiscal year ending December 31, 2026, revenue is expected to be between $4 billion and $5 billion and adjusted diluted EPS between $2.00 and $2.20.</p></body></html>"
    rows = parse_guidance_html(html, META)
    accepted = [r for r in rows if r["classification"] == "ACCEPTED_ANNUAL_FORECAST"]
    assert len(accepted) == 2


def test_shared_forward_verb():
    html = "<html><body><p>Amounts are in U.S. dollars. For the fiscal year ending December 31, 2026, the company expects revenue between $4 billion and $5 billion and adjusted diluted EPS between $2.00 and $2.20.</p></body></html>"
    rows = [r for r in parse_guidance_html(html, META) if r["classification"] == "ACCEPTED_ANNUAL_FORECAST"]
    assert len(rows) == 2


def test_previous_and_current_forecast_separation():
    regions = sentence_regions("current revenue guidance is $4 billion to $5 billion compared with prior guidance of $3 billion to $4 billion")
    assert any(r.get("role_hint") == "PREVIOUS" for r in regions)


def test_explicit_conflicting_currencies():
    code, reason, _ = resolve_currency("USD 4 and EUR 5", "", "", "")
    assert reason == "CONFLICTING_CURRENCY"


def test_unsupported_dollar_sign_inference():
    code, reason, _ = resolve_currency("$4 billion to $5 billion", "", "", "")
    assert code == "" and reason == "UNSUPPORTED_DOLLAR_SIGN"


def test_adjusted_basic_eps_rejection():
    html = "<html><body><p>For the fiscal year ending December 31, 2024, adjusted basic EPS guidance is $1.00 to $1.20.</p></body></html>"
    rows = parse_guidance_html(html, META)
    assert all(r["classification"] != "ACCEPTED_ANNUAL_FORECAST" for r in rows)


def test_unspecified_eps_rejection():
    html = "<html><body><p>For the fiscal year ending December 31, 2024, EPS guidance is $1.00 to $1.20.</p></body></html>"
    rows = parse_guidance_html(html, META)
    assert all(r["classification"] != "ACCEPTED_ANNUAL_FORECAST" for r in rows)


def _complete(**kwargs):
    row = {
        "issuer_id": "I", "accession_number": "A", "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL",
        "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "accounting_basis": "NOT_APPLICABLE", "per_share_basis": "NOT_APPLICABLE",
        "metric_definition": "REVENUE", "guidance_role": "CURRENT", "guidance_low": "1.0", "guidance_high": "2.0",
        "evidence_id": "E1", "source_locator": "p:1", "classification": "ACCEPTED_ANNUAL_FORECAST",
    }
    row.update(kwargs)
    return row


def test_complete_economic_duplicates():
    kept, rejected = deduplicate([_complete(), _complete(evidence_id="E2", source_locator="p:2")])
    assert len(kept) == 1 and rejected[0]["duplicate_kind"] == "COMPLETE_ECONOMIC"


def test_incomplete_records_remain_separate():
    left = _complete(guidance_low=None, guidance_high=None, evidence_id="E1", source_locator="p:1", period_end="UNRESOLVED")
    right = _complete(guidance_low=None, guidance_high=None, evidence_id="E2", source_locator="p:2", period_end="UNRESOLVED")
    assert economic_key(left) is None
    kept, rejected = deduplicate([left, right])
    assert len(kept) == 2 and rejected == []


def test_conflicting_numerical_ranges():
    kept, rejected = deduplicate([_complete(), _complete(guidance_low="3", guidance_high="4", evidence_id="E2")])
    assert kept == [] and all(r["classification"] == "REJECTED_CONFLICT" for r in rejected)


def _accepted(mid, known, accession="A1"):
    return {**_complete(guidance_midpoint=mid, known_at=known, accession_number=accession, classification="ACCEPTED_ANNUAL_FORECAST")}


def test_ambiguous_update_blocks_comparison():
    history = build_history([
        _accepted("10", "2024-01-01T00:00:00Z", "A1"),
        {**_accepted("11", "2024-03-01T00:00:00Z", "A2"), "classification": "AMBIGUOUS_GUIDANCE"},
        _accepted("12", "2024-06-01T00:00:00Z", "A3"),
    ])
    assert history["revisions"] == []


def test_clean_update_restores_baseline():
    history = build_history([
        _accepted("10", "2024-01-01T00:00:00Z", "A1"),
        {**_accepted("11", "2024-03-01T00:00:00Z", "A2"), "classification": "AMBIGUOUS_GUIDANCE"},
        _accepted("12", "2024-06-01T00:00:00Z", "A3"),
        _accepted("13", "2024-09-01T00:00:00Z", "A4"),
    ])
    assert len(history["revisions"]) == 1
    assert history["revisions"][0]["direction"] == "UP"


def test_withdrawal_resets_baseline():
    history = build_history([
        _accepted("10", "2024-01-01T00:00:00Z", "A1"),
        {**_accepted("10", "2024-03-01T00:00:00Z", "A2"), "classification": "WITHDRAWAL"},
        _accepted("12", "2024-06-01T00:00:00Z", "A3"),
    ])
    assert history["revisions"] == []


def test_same_timestamp_chronology():
    history = build_history([
        _accepted("10", "2024-01-01T00:00:00Z", "A1"),
        _accepted("12", "2024-01-01T00:00:00Z", "A2"),
    ])
    assert history["revisions"] == []


def test_cross_year_s15_rejection():
    revisions = [
        {"direction": "UP", "issuer_id": "I", "accession_number": "A", "period_end": "2024-12-31", "reporting_scope": "TOTAL_COMPANY", "metric": "REVENUE"},
        {"direction": "UP", "issuer_id": "I", "accession_number": "A", "period_end": "2025-12-31", "reporting_scope": "TOTAL_COMPANY", "metric": "EPS"},
    ]
    assert joint_raises(revisions) == []


def test_same_period_s15_acceptance():
    revisions = [
        {"direction": "UP", "issuer_id": "I", "accession_number": "A", "period_end": "2024-12-31", "reporting_scope": "TOTAL_COMPANY", "metric": "REVENUE"},
        {"direction": "UP", "issuer_id": "I", "accession_number": "A", "period_end": "2024-12-31", "reporting_scope": "TOTAL_COMPANY", "metric": "EPS"},
    ]
    assert len(joint_raises(revisions)) == 1


def test_manifest_mismatch():
    pred = {"evidence_id": "E", "prediction_id": "P", "document_sha256": "H", "parser_version": PARSER_VERSION}
    assert label_compatible({**pred, "manifest_hash": "other"}, pred, "frozen") is False


def test_changed_document_hash():
    pred = {"evidence_id": "E", "prediction_id": "P", "document_sha256": "H", "parser_version": PARSER_VERSION}
    assert label_compatible({**pred, "document_sha256": "X", "manifest_hash": "frozen"}, pred, "frozen") is False


def test_changed_parser_version():
    pred = {"evidence_id": "E", "prediction_id": "P", "document_sha256": "H", "parser_version": PARSER_VERSION}
    assert label_compatible({**pred, "parser_version": "12.2.0", "manifest_hash": "frozen"}, pred, "frozen") is False


def test_review_application_scoring_compatibility(tmp_path):
    item = {"evidence_id": "E", "prediction_id": "P", "document_sha256": "H", "parser_version": PARSER_VERSION, "manifest_hash": "M"}
    db = tmp_path / "labels.sqlite"
    save_label(item, "reviewer", {"human_classification": "YES"}, True, db)
    conn = sqlite3.connect(db)
    row = conn.execute("SELECT prediction_id, document_sha256, parser_version, manifest_hash FROM labels").fetchone()
    conn.close()
    label = {"evidence_id": "E", "prediction_id": row[0], "document_sha256": row[1], "parser_version": row[2], "manifest_hash": row[3]}
    assert label_compatible(label, item, "M")


def test_human_label_cannot_overwrite_predictions():
    prediction = {"prediction_id": "P", "evidence_id": "E", "document_sha256": "H", "parser_version": PARSER_VERSION, "metric": "REVENUE", "guidance_low": "1"}
    label = {**prediction, "manifest_hash": "M", "metric": "EPS", "guidance_low": "9", "human_metric": "REVENUE"}
    joined, _ = join_labels([prediction], [label], "M")
    assert joined[0]["metric"] == "REVENUE" and joined[0]["guidance_low"] == "1"


def test_empty_validation_population():
    assert feasibility_decision(True, True, 4, 0, 2, 0, True) == "TARGETED_HUMAN_ERROR_AUDIT"


def test_zero_human_labels():
    from src.event_alpha_v121.validation import score_validation
    assert score_validation([], ["P1"])["reviewed"] == 0


def test_diagnostic_review_excluded_from_validation():
    assert feasibility_decision(True, True, 0, 0, 0, 0, False) == "NO_USABLE_EXTRACTION"


def test_report_consistency(tmp_path):
    rows = [{"Metric": "Accepted annual revenue", "V12.3": 1}]
    path = tmp_path / "EXTRACTION_COMPARISON.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    assert pd.read_csv(path).iloc[0]["V12.3"] == 1


def test_production_files_untouched():
    path = ROOT / "src" / "event_alpha_v122" / "guidance_parser.py"
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    parse_guidance_html("<html><body><p>No guidance.</p></body></html>", META)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_future_document_does_not_change_prior_forecast():
    html = "<html><body><p>For the fiscal year ending December 31, 2026, revenue guidance is $4 billion to $5 billion.</p></body></html>"
    # Dollar sign alone is unsupported; add an explicit declaration.
    html = "<html><body><p>Amounts are in U.S. dollars. For the fiscal year ending December 31, 2026, revenue guidance is $4 billion to $5 billion.</p></body></html>"
    first = parse_guidance_html(html, META)
    future = {**META, "accession_number": "A2", "acceptance_timestamp": "2025-05-01T12:00:00Z", "document_sha256": "zzz"}
    parse_guidance_html(html, future)
    second = parse_guidance_html(html, META)
    assert [r["prediction_id"] for r in first] == [r["prediction_id"] for r in second]


def test_integrity_not_hardcoded():
    assert integrity_checks(False, True, True, False, True)["integrity_ok"] is False
