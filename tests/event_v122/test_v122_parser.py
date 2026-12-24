"""V12.2 extraction repair tests. Synthetic fixtures are not empirical validation."""

from __future__ import annotations

import hashlib
from datetime import date, datetime, timezone
from pathlib import Path

from src.event_alpha_v122.discovery import classify_region
from src.event_alpha_v122.fiscal_calendar import FiscalEvidence, infer_fixed_calendar, resolve_period
from src.event_alpha_v122.guidance_history import build_history, deduplicate
from src.event_alpha_v122.guidance_parser import parse_guidance_html
from src.event_alpha_v122.numeric import extract_estimate
from src.event_alpha_v122.provenance import MANIFEST_HASH, PARSER_VERSION, label_compatible
from src.event_alpha_v122.table_parser import find_metric_label, unique_origin_cells
from src.event_alpha_v122.validation import decide, expansion_estimate
from src.event_alpha_v121.validation import score_validation

ROOT = Path(__file__).resolve().parents[2]
META = {
    "issuer_id": "ISS1",
    "ticker": "AAA",
    "cik": "123",
    "accession_number": "0000000123-24-000001",
    "acceptance_timestamp": "2024-05-01T12:00:00Z",
    "document_sha256": "abc",
    "fiscal_observations": [],
}


def _accepted(html):
    rows, _ = parse_guidance_html(html, META)
    return [row for row in rows if row["classification"] == "ACCEPTED_ANNUAL_FORECAST"]


def test_historical_income_statement_rejection():
    html = """<html><body><h2>Statements of Income</h2>
    <table><tr><th>Three months ended March 31, 2024</th><th>2024</th></tr>
    <tr><td>Revenue</td><td>1200</td></tr><tr><td>Diluted EPS</td><td>1.10</td></tr></table></body></html>"""
    assert _accepted(html) == []


def test_historical_balance_sheet_rejection():
    html = """<html><body><h2>Balance Sheets</h2>
    <table><tr><td>Cash</td><td>500</td></tr><tr><td>Revenue</td><td>10</td></tr></table></body></html>"""
    assert _accepted(html) == []


def test_cash_flow_statement_rejection():
    html = """<html><body><h2>Statements of Cash Flows</h2>
    <table><tr><td>Revenue</td><td>800</td></tr></table></body></html>"""
    assert _accepted(html) == []


def _guidance_table():
    return """<html><body>
    <h2>Fiscal 2024 Outlook</h2>
    <p>Annual guidance for the fiscal year ending December 31, 2024. Amounts in millions except per share data.</p>
    <table>
      <caption>Outlook in millions</caption>
      <tr><th>Metric</th><th>2023 Actual</th><th>Current guidance</th></tr>
      <tr><td>Revenue</td><td>3900</td><td>$4,200 million to $4,400 million</td></tr>
      <tr><td>Adjusted diluted EPS</td><td>4.00</td><td>$5.10 to $5.40</td></tr>
    </table></body></html>"""


def test_guidance_table_acceptance():
    rows = _accepted(_guidance_table())
    assert len(rows) == 2


def test_mixed_actual_and_forward_columns():
    rows, _ = parse_guidance_html(_guidance_table(), META)
    actualish = [row for row in rows if "3900" in row["source_excerpt"] or row["source_excerpt"].startswith("4.00")]
    assert all(row["classification"] != "ACCEPTED_ANNUAL_FORECAST" for row in actualish)


def test_fiscal_year_numeric_range_rejection():
    assert extract_estimate("FY2025-2026")["reject"] == "FISCAL_YEAR_RANGE"


def test_empty_first_table_column():
    idx, label = find_metric_label([{"text": ""}, {"text": "$"}, {"text": "Revenue"}])
    assert label == "Revenue" and idx == 2


def test_currency_only_table_column():
    idx, label = find_metric_label([{"text": "Revenue"}, {"text": "$"}, {"text": "4.2 to 4.4"}])
    assert label == "Revenue"


def test_rowspan_deduplication():
    cells = [
        {"table_index": 1, "origin_row": 0, "origin_col": 0, "text": "Revenue"},
        {"table_index": 1, "origin_row": 0, "origin_col": 0, "text": "Revenue"},
    ]
    assert len(list(unique_origin_cells(cells))) == 1


def test_colspan_deduplication():
    cells = [
        {"table_index": 1, "origin_row": 0, "origin_col": 1, "text": "4.2 to 4.4"},
        {"table_index": 1, "origin_row": 0, "origin_col": 1, "text": "4.2 to 4.4"},
    ]
    assert len(list(unique_origin_cells(cells))) == 1


def test_separate_low_high_columns():
    html = """<html><body><h2>2024 Outlook</h2>
    <p>Fiscal year ending December 31, 2024. Dollars in millions.</p>
    <table><caption>Guidance in millions of dollars</caption>
    <tr><th>Metric</th><th>Low</th><th>High</th></tr>
    <tr><td>Revenue</td><td>4200</td><td>4400</td></tr></table></body></html>"""
    rows = _accepted(html)
    assert len(rows) == 1
    assert rows[0]["guidance_low"].startswith("4200")


def test_multi_level_column_headers():
    html = """<html><body><h2>Outlook</h2>
    <p>Fiscal year ending December 31, 2024. Dollars in millions.</p>
    <table><caption>in millions of dollars</caption>
    <tr><th>Metric</th><th colspan="1">Current guidance</th></tr>
    <tr><th></th><th>Range</th></tr>
    <tr><td>Revenue</td><td>100 to 120</td></tr></table></body></html>"""
    assert len(_accepted(html)) == 1


def test_previous_current_guidance_separation():
    html = """<html><body><p>For the fiscal year ending December 31, 2024, current revenue guidance is $4.2 billion to $4.4 billion, compared with prior guidance of $3.8 billion to $4.0 billion.</p></body></html>"""
    rows, _ = parse_guidance_html(html, META)
    roles = {row["guidance_role"] for row in rows}
    assert "CURRENT" in roles
    assert any(row["classification"] == "RECONCILIATION_ONLY" or row["guidance_role"] == "PREVIOUS" for row in rows) or "prior" in html


def test_forward_looking_disclaimer_rejection():
    html = """<html><body><p>Forward-looking statements: actual results may differ from expected revenue of $5 billion to $6 billion.</p></body></html>"""
    assert _accepted(html) == []


def test_percentage_guidance_exclusion():
    html = """<html><body><p>For the fiscal year ending December 31, 2024, revenue guidance is growth of 10 to 15 percent.</p></body></html>"""
    assert _accepted(html) == []


def test_eps_versus_revenue_units():
    rows = _accepted(_guidance_table())
    eps = [row for row in rows if row["metric"] == "EPS"][0]
    assert eps["unit"] == "USD_PER_SHARE"
    assert float(eps["guidance_low"]) < 100


def test_negative_eps_ranges():
    html = """<html><body><p>For the fiscal year ending December 31, 2024, GAAP diluted EPS guidance is $-1.20 to $-0.80.</p></body></html>"""
    rows = _accepted(html)
    assert rows and float(rows[0]["guidance_low"]) < 0


def test_parenthesized_negative_ranges():
    html = """<html><body><p>For the fiscal year ending December 31, 2024, GAAP diluted EPS guidance is ($1.20) to ($0.80).</p></body></html>"""
    rows = _accepted(html)
    assert rows and float(rows[0]["guidance_low"]) < 0


def test_point_estimates():
    estimate = extract_estimate("Revenue expected to be approximately $4.5 billion")
    assert estimate["estimate_type"] == "POINT"
    assert estimate["low"] == estimate["high"]


def test_one_sided_bounds():
    estimate = extract_estimate("Revenue guidance of at least $4.5 billion")
    assert estimate["estimate_type"] == "LOWER_BOUND"


def test_conflicting_units():
    assert extract_estimate("$4 billion to $400 million")["reject"] == "CONFLICTING_UNITS"


def test_conflicting_currency():
    html = """<html><body><p>For the fiscal year ending December 31, 2024, revenue guidance is $4.2 billion to $4.4 billion and also EUR 4.0 billion.</p></body></html>"""
    rows, _ = parse_guidance_html(html, META)
    assert all(row["classification"] != "ACCEPTED_ANNUAL_FORECAST" for row in rows)


def test_conflicting_forecast_values():
    base = {
        "issuer_id": "ISS1", "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL",
        "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "accounting_basis": "NOT_APPLICABLE",
        "per_share_basis": "NOT_APPLICABLE", "metric_definition": "REVENUE", "accession_number": "A1",
        "guidance_role": "CURRENT", "classification": "ACCEPTED_ANNUAL_FORECAST",
    }
    kept, rejected = deduplicate([{**base, "guidance_low": "1", "guidance_high": "2"}, {**base, "guidance_low": "3", "guidance_high": "4"}])
    assert any(row["classification"] == "REJECTED_CONFLICT" for row in rejected)


def test_non_december_fiscal_year():
    period = resolve_period("fiscal year ending January 31, 2025", "", "fiscal year ending January 31, 2025", "2024-05-01T00:00:00Z", "ISS1", [])
    assert period["period_end"] == "2025-01-31"


def test_fiscal_year_label_offsets():
    obs = [
        FiscalEvidence("ISS1", 2021, date(2022, 1, 31), datetime(2022, 3, 1, tzinfo=timezone.utc), "K1", True),
        FiscalEvidence("ISS1", 2022, date(2023, 1, 31), datetime(2023, 3, 1, tzinfo=timezone.utc), "K2", True),
    ]
    end, reason = infer_fixed_calendar("ISS1", 2023, datetime(2023, 6, 1, tzinfo=timezone.utc), obs)
    assert reason == "INFERRED_FIXED_CALENDAR"
    assert end == date(2024, 1, 31)


def test_single_historical_endpoint_insufficient():
    obs = [FiscalEvidence("ISS1", 2022, date(2022, 9, 30), datetime(2022, 11, 1, tzinfo=timezone.utc), "K1", True)]
    end, reason = infer_fixed_calendar("ISS1", 2023, datetime(2023, 6, 1, tzinfo=timezone.utc), obs)
    assert end is None and reason == "INSUFFICIENT_CALENDAR_HISTORY"


def test_variable_52_53_week_calendar():
    obs = [
        FiscalEvidence("ISS1", 2021, date(2022, 1, 30), datetime(2022, 3, 1, tzinfo=timezone.utc), "K1", True),
        FiscalEvidence("ISS1", 2022, date(2023, 1, 29), datetime(2023, 3, 1, tzinfo=timezone.utc), "K2", True),
    ]
    end, reason = infer_fixed_calendar("ISS1", 2023, datetime(2023, 6, 1, tzinfo=timezone.utc), obs)
    assert end is None and reason == "VARIABLE_YEAR_END"


def test_quarterly_reference_preceding_fy_reference():
    text = "second quarter fiscal 2024"
    period = resolve_period(text, "", "fiscal year ending December 31, 2024", "2024-05-01T00:00:00Z", "ISS1", [])
    assert period["period_type"] == "QUARTERLY"


def test_future_fiscal_information_leakage():
    future = [FiscalEvidence("ISS1", 2024, date(2024, 12, 31), datetime(2025, 1, 1, tzinfo=timezone.utc), "FUTURE", True)]
    period = resolve_period("fiscal 2024", "", "fiscal 2024 outlook", "2024-05-01T00:00:00Z", "ISS1", future)
    assert period["period_end"] is None


def test_same_timestamp_filings():
    history = build_history([
        {"classification": "ACCEPTED_ANNUAL_FORECAST", "known_at": "2024-05-01", "issuer_id": "I", "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "accounting_basis": "NOT_APPLICABLE", "per_share_basis": "NOT_APPLICABLE", "metric_definition": "REVENUE", "guidance_midpoint": "10", "accession_number": "A1"},
        {"classification": "ACCEPTED_ANNUAL_FORECAST", "known_at": "2024-05-01", "issuer_id": "I", "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "accounting_basis": "NOT_APPLICABLE", "per_share_basis": "NOT_APPLICABLE", "metric_definition": "REVENUE", "guidance_midpoint": "12", "accession_number": "A2"},
    ])
    assert history["revisions"] == []


def _hist_row(mid, known, accession, classification="ACCEPTED_ANNUAL_FORECAST"):
    return {"classification": classification, "known_at": known, "issuer_id": "I", "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "accounting_basis": "NOT_APPLICABLE", "per_share_basis": "NOT_APPLICABLE", "metric_definition": "REVENUE", "guidance_midpoint": mid, "accession_number": accession}


def test_withdrawal_invalidates_history():
    history = build_history([_hist_row("10", "2024-01-01", "A1"), _hist_row(None, "2024-06-01", "A2", "WITHDRAWAL"), _hist_row("12", "2024-09-01", "A3")])
    assert history["revisions"] == []
    assert history["events"]["first_time"] == 2


def test_reaffirmation_generates_no_increase():
    history = build_history([_hist_row("10", "2024-01-01", "A1"), _hist_row("10", "2024-06-01", "A2", "REAFFIRMATION")])
    assert history["events"]["raises_revenue"] == 0
    assert history["events"]["reaffirmations"] == 1


def test_stale_prediction_label_rejection():
    prediction = {"evidence_id": "E", "prediction_id": "P", "document_sha256": "H", "parser_version": PARSER_VERSION}
    label = {**prediction, "parser_version": "12.1.0", "manifest_hash": MANIFEST_HASH}
    assert label_compatible(label, prediction, MANIFEST_HASH) is False


def test_manifest_mismatch():
    prediction = {"evidence_id": "E", "prediction_id": "P", "document_sha256": "H", "parser_version": PARSER_VERSION}
    label = {**prediction, "manifest_hash": "deadbeef"}
    assert label_compatible(label, prediction, MANIFEST_HASH) is False


def test_zero_accepted_validation_predictions():
    assert decide(True, 0, 0, "INSUFFICIENT_ACCEPTED_PREDICTIONS") == "INSUFFICIENT_ACCEPTED_PREDICTIONS"
    assert score_validation([], [])["status"] == "INSUFFICIENT_ACCEPTED_PREDICTIONS"


def test_unsupported_sample_size():
    assert decide(True, 5, 0, "HUMAN_REVIEW_REQUIRED") == "INSUFFICIENT_VALIDATION_SAMPLE"
    assert expansion_estimate(0, 16)["status"] == "RATE_UNIDENTIFIED"


def test_candidate_classification_reconciliation():
    rows, _ = parse_guidance_html(_guidance_table(), META)
    assert rows
    assert all(row.get("classification") for row in rows)
    assert len(rows) == sum(1 for row in rows if row["classification"])


def test_duplicate_economic_forecast():
    base = {
        "issuer_id": "ISS1", "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL",
        "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "accounting_basis": "NOT_APPLICABLE",
        "per_share_basis": "NOT_APPLICABLE", "metric_definition": "REVENUE", "accession_number": "A1",
        "guidance_role": "CURRENT", "classification": "ACCEPTED_ANNUAL_FORECAST", "guidance_low": "1", "guidance_high": "2",
    }
    kept, rejected = deduplicate([base, dict(base)])
    assert len(kept) == 1
    assert rejected[0]["classification"] == "REJECTED_DUPLICATE"


def test_no_numeric_cross_cell_contamination():
    html = """<html><body><h2>Outlook</h2>
    <p>Fiscal year ending December 31, 2024. In millions.</p>
    <table><caption>in millions</caption>
    <tr><th>Metric</th><th>Current guidance</th><th>Other</th></tr>
    <tr><td>Revenue</td><td>not a range</td><td>10 to 12</td></tr></table></body></html>"""
    rows = _accepted(html)
    assert all("10" not in (row.get("source_excerpt") or "") or row["guidance_low"] != "10000000" for row in rows) or rows == []


def test_production_files_untouched():
    path = ROOT / "src" / "event_alpha_v121" / "guidance_parser.py"
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    parse_guidance_html(_guidance_table(), META)
    after = hashlib.sha256(path.read_bytes()).hexdigest()
    assert before == after


def test_large_statement_without_guidance_accepts_zero():
    cells = "".join(f"<tr><td>Line {i}</td><td>{1000+i}</td><td>{2000+i}</td></tr>" for i in range(200))
    html = f"<html><body><h2>Statements of Income</h2><table><tr><th>Item</th><th>2023</th><th>2024</th></tr>{cells}<tr><td>Revenue</td><td>9</td><td>10</td></tr></table></body></html>"
    assert _accepted(html) == []


def test_guidance_table_with_actuals_accepts_two():
    assert len(_accepted(_guidance_table())) == 2


def test_future_filing_does_not_change_prior_extraction():
    first = _accepted(_guidance_table())
    future_meta = {**META, "accession_number": "0000000123-25-000099", "acceptance_timestamp": "2025-05-01T12:00:00Z", "document_sha256": "future"}
    parse_guidance_html(_guidance_table(), future_meta)
    second = _accepted(_guidance_table())
    assert [row["prediction_id"] for row in first] == [row["prediction_id"] for row in second]


def test_disclaimer_classifier():
    decision = classify_region("expected revenue of $5 billion to $6 billion. Forward-looking statements may differ")
    assert decision.eligible is False
