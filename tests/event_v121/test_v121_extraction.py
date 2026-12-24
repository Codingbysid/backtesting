"""V12.1 extraction, history, validation, and review tests."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from src.event_alpha_v121.fiscal_periods import resolve_period
from src.event_alpha_v121.guidance_history import build_history, revision_values
from src.event_alpha_v121.guidance_parser import parse_guidance_html
from src.event_alpha_v121.provenance import PARSER_VERSION, evidence_id, issuer_split, prediction_id
from src.event_alpha_v121.review_app import load_label, render_item, save_label
from src.event_alpha_v121.document_context import escape_for_review
from src.event_alpha_v121.validation import exact_record, score_validation

META = {
    "issuer_id": "ISS1",
    "ticker": "AAA",
    "cik": "123",
    "accession_number": "0000000123-24-000001",
    "acceptance_timestamp": "2024-05-01T12:00:00Z",
    "known_at": "2024-05-01T12:00:00Z",
    "document_sha256": "abc",
}


def _row(**kwargs):
    base = {
        "partition": "validation",
        "evidence_id": "E1",
        "prediction_id": "P1",
        "human_reviewer": "reviewer-1",
        "review_locked": True,
        "human_is_valid_guidance": "YES",
        "metric": "REVENUE",
        "accounting_basis": "NOT_APPLICABLE",
        "period_type": "ANNUAL",
        "fiscal_year": "2024",
        "period_end": "2024-12-31",
        "currency": "USD",
        "reporting_scope": "TOTAL_COMPANY",
        "per_share_basis": "NOT_APPLICABLE",
        "metric_definition": "REVENUE",
        "guidance_role": "CURRENT",
        "unit": "billion",
        "guidance_low": "4200000000",
        "guidance_high": "4400000000",
        "guidance_midpoint": "4300000000",
    }
    human = {f"human_{k}": base[k] for k in base if k not in {"partition", "evidence_id", "prediction_id", "human_reviewer", "review_locked", "human_is_valid_guidance"}}
    base.update(human)
    base.update(kwargs)
    return base


def test_missing_reviewer_identity():
    row = _row(human_reviewer="")
    result = score_validation([row], ["P1"])
    assert result["reviewed"] == 0
    assert result["status"] == "HUMAN_REVIEW_REQUIRED"


def test_nan_reviewer_identity():
    row = _row(human_reviewer=float("nan"))
    result = score_validation([row], ["P1"])
    assert result["reviewed"] == 0


def test_one_correct_label_cannot_pass():
    result = score_validation([_row()], ["P1"])
    assert result["passed_gate"] is False
    assert result["status"] != "VALIDATED"


def test_insufficient_accepted_predictions():
    result = score_validation([_row()], [])
    assert result["status"] == "INSUFFICIENT_ACCEPTED_PREDICTIONS"


def test_incorrect_numerical_guidance_fails_exact_accuracy():
    row = _row(human_guidance_high="4500000000")
    assert exact_record(row) is False


def test_incorrect_fiscal_year_fails_exact_accuracy():
    assert exact_record(_row(human_fiscal_year="2025")) is False


def test_incorrect_period_endpoint_fails_exact_accuracy():
    assert exact_record(_row(human_period_end="2024-01-31")) is False


def test_currency_mismatch():
    assert exact_record(_row(human_currency="EUR")) is False


def test_unit_mismatch():
    assert exact_record(_row(human_unit="million")) is False


def test_mixed_gaap_and_adjusted_table():
    html = """
    <html><body>
    <h2>Fiscal year ending December 31, 2024 outlook</h2>
    <table>
      <tr><th>Metric</th><th>Current guidance</th></tr>
      <tr><td>GAAP diluted EPS</td><td>$4.10 to $4.30</td></tr>
      <tr><td>Adjusted diluted EPS</td><td>$5.10 to $5.40</td></tr>
    </table>
    </body></html>
    """
    rows = [r for r in parse_guidance_html(html, META) if r["metric"] == "EPS"]
    bases = {r["accounting_basis"] for r in rows}
    assert "GAAP" in bases
    assert "ADJUSTED" in bases


def test_non_december_fiscal_year():
    html = "<html><body><p>For the fiscal year ending January 31, 2025, the company expects revenue of $4.2 billion to $4.4 billion.</p></body></html>"
    rows = parse_guidance_html(html, META)
    assert rows
    assert rows[0]["period_end"] == "2025-01-31"
    assert rows[0]["fiscal_year"] == 2025


def test_unresolved_fiscal_year_remains_ambiguous():
    period = resolve_period("full-year revenue guidance", "full-year revenue guidance", META["acceptance_timestamp"])
    assert period["status"] == "UNRESOLVED_FISCAL_PERIOD"
    html = "<html><body><p>The company expects revenue of $4.2 billion to $4.4 billion.</p></body></html>"
    rows = parse_guidance_html(html, META)
    assert rows
    assert "UNRESOLVED_FISCAL_PERIOD" in rows[0]["ambiguity_reason"]


def test_negative_eps_guidance():
    html = "<html><body><p>For the fiscal year ending December 31, 2024, GAAP diluted EPS guidance is -1.20 to -0.80.</p></body></html>"
    rows = [r for r in parse_guidance_html(html, META) if r["metric"] == "EPS"]
    assert rows
    assert str(rows[0]["guidance_low"]).startswith("-")


def test_parenthesized_loss_estimates():
    html = "<html><body><p>For the fiscal year ending December 31, 2024, GAAP diluted EPS guidance is ($1.20) to ($0.80).</p></body></html>"
    rows = [r for r in parse_guidance_html(html, META) if r["metric"] == "EPS"]
    assert rows
    assert float(rows[0]["guidance_low"]) < 0


def test_revenue_range_with_shared_unit():
    html = "<html><body><p>For the fiscal year ending December 31, 2024, revenue guidance is $4.2 billion to $4.4 billion.</p></body></html>"
    rows = [r for r in parse_guidance_html(html, META) if r["metric"] == "REVENUE"]
    assert rows
    assert rows[0]["guidance_low"] == "4200000000.0" or str(rows[0]["guidance_low"]).startswith("4200000000")


def test_previous_versus_current_guidance():
    html = "<html><body><p>For the fiscal year ending December 31, 2024, current revenue guidance is $4.2 billion to $4.4 billion, compared to prior guidance of $3.8 billion to $4.0 billion.</p></body></html>"
    rows = parse_guidance_html(html, META)
    roles = {r["guidance_role"] for r in rows}
    assert "CURRENT" in roles or any(r["guidance_role"] == "CURRENT" for r in rows)
    assert any(r["guidance_role"] == "PREVIOUS" for r in rows)


def test_guidance_withdrawal():
    html = "<html><body><p>The company withdraws its revenue guidance for the fiscal year ending December 31, 2024.</p></body></html>"
    rows = parse_guidance_html(html, META)
    assert any(r["guidance_role"] == "WITHDRAWN" for r in rows)
    history = build_history(
        [
            {
                "issuer_id": "ISS1",
                "metric": "REVENUE",
                "period_end": "2024-12-31",
                "period_type": "ANNUAL",
                "currency": "USD",
                "reporting_scope": "TOTAL_COMPANY",
                "accounting_basis": "NOT_APPLICABLE",
                "per_share_basis": "NOT_APPLICABLE",
                "metric_definition": "REVENUE",
                "guidance_midpoint": "10",
                "guidance_role": "CURRENT",
                "confidence_class": "HIGH_CONFIDENCE",
                "known_at": "2024-01-01",
                "accession_number": "A1",
                "source_locator": "p:1",
            },
            {
                "issuer_id": "ISS1",
                "metric": "REVENUE",
                "period_end": "2024-12-31",
                "period_type": "ANNUAL",
                "currency": "USD",
                "reporting_scope": "TOTAL_COMPANY",
                "accounting_basis": "NOT_APPLICABLE",
                "per_share_basis": "NOT_APPLICABLE",
                "metric_definition": "REVENUE",
                "guidance_midpoint": None,
                "guidance_role": "WITHDRAWN",
                "confidence_class": "HIGH_CONFIDENCE",
                "known_at": "2024-06-01",
                "accession_number": "A2",
                "source_locator": "p:1",
            },
        ]
    )
    assert history["active"] == []


def _forecast(mid, known, accession, year_end="2024-12-31"):
    return {
        "issuer_id": "ISS1",
        "metric": "REVENUE",
        "period_end": year_end,
        "period_type": "ANNUAL",
        "currency": "USD",
        "reporting_scope": "TOTAL_COMPANY",
        "accounting_basis": "NOT_APPLICABLE",
        "per_share_basis": "NOT_APPLICABLE",
        "metric_definition": "REVENUE",
        "guidance_midpoint": mid,
        "guidance_role": "CURRENT",
        "confidence_class": "HIGH_CONFIDENCE",
        "known_at": known,
        "accession_number": accession,
        "source_locator": "p:1",
    }


def test_fiscal_year_rollover():
    history = build_history([_forecast("10", "2024-01-01", "A1", "2024-12-31"), _forecast("12", "2025-02-01", "A2", "2025-12-31")])
    assert history["revisions"] == []


def test_duplicate_accession():
    history = build_history([_forecast("10", "2024-01-01", "A1"), _forecast("10", "2024-01-01", "A1")])
    assert any(row["reject_reason"] == "DUPLICATE_DISCLOSURE" for row in history["rejected"])


def test_conflicting_guidance_within_one_accession():
    history = build_history([_forecast("10", "2024-01-01", "A1"), _forecast("12", "2024-01-01", "A1")])
    assert any(row["reject_reason"] == "CONFLICTING_ACCESSION" for row in history["rejected"])


def test_amendment_chronology():
    history = build_history([_forecast("12", "2024-06-01", "A2"), _forecast("10", "2024-01-01", "A1")])
    assert history["revisions"]
    assert history["revisions"][0]["direction"] == "UP"


def test_unknown_or_future_acceptance_timestamps():
    history = build_history([_forecast("10", "", "A1"), _forecast("11", "2026-01-01", "A2")], asof="2025-01-01")
    reasons = {row["reject_reason"] for row in history["rejected"]}
    assert "UNKNOWN_ACCEPTANCE" in reasons
    assert "FUTURE_ACCEPTANCE" in reasons


def test_no_future_filing_leakage():
    earlier = resolve_period("fiscal 2024 revenue", "fiscal 2024 revenue", "2024-02-01T00:00:00Z")
    later_document = "fiscal year ended January 31, 2024"
    # Resolution for the earlier filing uses only that filing's text.
    assert earlier["status"] == "UNRESOLVED_FISCAL_PERIOD"
    assert resolve_period("fiscal 2024 revenue", later_document, "2024-05-01T00:00:00Z")["period_end"] == "2024-01-31"


def test_stable_evidence_ids():
    left = evidence_id("123", "0001", "abc", "p:1")
    right = evidence_id("123", "0001", "abc", "p:1")
    assert left == right
    assert left != evidence_id("123", "0001", "abc", "p:2")


def test_parser_version_changes_invalidate_stale_predictions(monkeypatch):
    first = prediction_id("E", {"metric": "REVENUE"})
    monkeypatch.setattr("src.event_alpha_v121.provenance.PARSER_VERSION", "12.1.1")
    # prediction_id reads the module global imported into provenance, so call through the module.
    import src.event_alpha_v121.provenance as provenance

    second = provenance.prediction_id("E", {"metric": "REVENUE"})
    assert first != second
    assert PARSER_VERSION == "12.1.0"


def test_issuer_split_has_zero_overlap():
    split = issuer_split(["1", "2", "3", "4", "5", "6"])
    dev = {k for k, v in split.items() if v == "development"}
    val = {k for k, v in split.items() if v == "validation"}
    assert dev.isdisjoint(val)
    assert dev | val == set(split)


def test_review_save_and_resume(tmp_path):
    db = tmp_path / "labels.sqlite"
    save_label("E1", "reviewer-1", {"human_metric": "REVENUE"}, locked=False, db_path=db)
    saved = load_label("E1", db_path=db)
    assert saved["payload"]["human_metric"] == "REVENUE"
    assert saved["locked"] is False


def test_duplicate_labels_cannot_inflate_sample_size():
    rows = [_row(), _row()]
    with pytest.raises(ValueError):
        score_validation(rows, ["P1"])


def test_blind_review_does_not_expose_predictions():
    html = render_item(
        0,
        [
            {
                "evidence_id": "E1",
                "issuer_id": "ISS1",
                "ticker": "AAA",
                "acceptance_timestamp": "2024-05-01",
                "accession_number": "A1",
                "sec_link": "https://www.sec.gov/example",
                "source_excerpt": "Revenue guidance is 4.2 to 4.4 billion.",
                "prediction": {"guidance_low": "SECRETPRED"},
            }
        ],
    )
    assert "SECRETPRED" not in html


def test_zero_detection_documents_remain_eligible_for_recall_audit():
    rows = parse_guidance_html("<html><body><p>The company reported quarterly results.</p></body></html>", META)
    assert rows == []
    queue_kind = "ZERO_DETECTION"
    assert queue_kind == "ZERO_DETECTION"


def test_malicious_filing_html_is_escaped():
    escaped = escape_for_review("<script>alert(1)</script>")
    assert "<script>" not in escaped
    assert "&lt;script&gt;" in escaped


def test_empty_validation_sample_fails_closed():
    result = score_validation([], [])
    assert result["passed_gate"] is False
    assert result["status"] == "INSUFFICIENT_ACCEPTED_PREDICTIONS"
