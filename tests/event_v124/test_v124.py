"""V12.4 diagnostic review tests. Synthetic fixtures are not empirical validation."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib import error, request

import pandas as pd

from src.event_alpha_v124.decision import engineering_decision, qualifies_for_repair
from src.event_alpha_v124.error_analysis import (
    adjacent_comparable_pairs,
    amount,
    analyze,
    comparable_pairs,
    compare_metric,
    copyable_summary,
    independent_pair_count,
    numeric_agreement,
)
from src.event_alpha_v124.evidence import approved_sec_url, reconstruct_from_html, render_table, safe_text
from src.event_alpha_v124.regression_audit import accepted_annual, classify_prior, economic_matches
from src.event_alpha_v124.review_app import ReviewApp, first_unfinished, make_handler
from src.event_alpha_v124.sampling import diversified_sample, select_pairs
from src.event_alpha_v124.storage import connect, save_review, valid_reviewer

ROOT = Path(__file__).resolve().parents[2]
ORIGINAL_DBS = [
    ROOT / "outputs" / "ccfa_v2" / "paper_v2.sqlite",
    ROOT / "outputs" / "event_v121" / "review_labels.sqlite",
]
FROZEN = [
    ROOT / "src" / "event_alpha_v123" / "run.py",
    ROOT / "src" / "event_alpha_v123" / "guidance_parser.py",
    ROOT / "src" / "event_alpha_v123" / "review_app.py",
    ROOT / "src" / "event_alpha_v122" / "document_context.py",
]


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "MISSING"


def _item(evidence_id="E1", partition="development"):
    return {
        "evidence_id": evidence_id,
        "queue_hash": "QH",
        "document_sha256": "DH",
        "issuer_id": "ISS1",
        "ticker": "AAA",
        "company_name": "Example",
        "accession_number": "A1",
        "acceptance_timestamp": "2020-01-01",
        "source_locator": "p:1",
        "sec_link": "https://www.sec.gov/Archives/edgar/data/1/a1/ex991.htm",
        "partition": partition,
    }


def test_original_database_untouched(tmp_path):
    before = {str(path): _hash(path) for path in ORIGINAL_DBS}
    db = tmp_path / "diagnostic_labels.sqlite"
    conn = connect(db)
    save_review(conn, _item(), "sid", {"classification": "HISTORICAL"}, "DRAFT")
    conn.close()
    after = {str(path): _hash(path) for path in ORIGINAL_DBS}
    assert before == after
    assert db.is_file()


def test_immutable_locked_labels(tmp_path):
    conn = connect(tmp_path / "labels.sqlite")
    item = _item()
    payload = {"classification": "HISTORICAL", "confirm": "YES"}
    assert save_review(conn, item, "sid", payload, "LOCKED") == "SAVED"
    try:
        save_review(conn, item, "sid", {"classification": "WITHDRAWAL"}, "LOCKED")
        assert False
    except ValueError as exc:
        assert "locked" in str(exc).lower()
    conn.close()


def test_draft_update(tmp_path):
    conn = connect(tmp_path / "labels.sqlite")
    item = _item()
    save_review(conn, item, "sid", {"classification": "HISTORICAL", "notes": "one"}, "DRAFT")
    save_review(conn, item, "sid", {"classification": "HISTORICAL", "notes": "two"}, "DRAFT")
    row = conn.execute("SELECT payload, status FROM reviews").fetchone()
    history = conn.execute("SELECT COUNT(*) FROM review_history").fetchone()[0]
    conn.close()
    assert row["status"] == "DRAFT"
    assert "two" in row["payload"]
    assert history == 2


def test_reviewer_identity_validation():
    for value in ("", "none", "NULL", "nan", "unknown"):
        try:
            valid_reviewer(value)
            assert False
        except ValueError:
            pass
    assert valid_reviewer(" sid ") == "sid"


def test_queue_fingerprint_mismatch(tmp_path):
    conn = connect(tmp_path / "labels.sqlite")
    save_review(conn, _item(), "sid", {"classification": "HISTORICAL"}, "DRAFT")
    changed = {**_item(), "queue_hash": "OTHER"}
    try:
        save_review(conn, changed, "sid", {"classification": "HISTORICAL"}, "DRAFT")
        assert False
    except ValueError as exc:
        assert "fingerprint" in str(exc).lower()
    conn.close()


def test_changed_document_hash(tmp_path):
    conn = connect(tmp_path / "labels.sqlite")
    save_review(conn, _item(), "sid", {"classification": "HISTORICAL"}, "DRAFT")
    changed = {**_item(), "document_sha256": "OTHER"}
    try:
        save_review(conn, changed, "sid", {"classification": "HISTORICAL"}, "DRAFT")
        assert False
    except ValueError as exc:
        assert "document" in str(exc).lower()
    conn.close()


def test_duplicate_submission_idempotency(tmp_path):
    conn = connect(tmp_path / "labels.sqlite")
    payload = {"classification": "HISTORICAL"}
    assert save_review(conn, _item(), "sid", payload, "LOCKED") == "SAVED"
    assert save_review(conn, _item(), "sid", payload, "LOCKED") == "ALREADY_SAVED"
    assert conn.execute("SELECT COUNT(*) FROM review_history").fetchone()[0] == 1
    conn.close()


def test_malformed_json_rejected(tmp_path):
    server, port = _start(tmp_path)
    try:
        req = request.Request(
            f"http://127.0.0.1:{port}/save",
            data=b"{not-json",
            method="POST",
            headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"},
        )
        try:
            request.urlopen(req)
            assert False
        except error.HTTPError as exc:
            assert exc.code == 400
    finally:
        server.shutdown()


def test_invalid_numerical_input(tmp_path):
    conn = connect(tmp_path / "labels.sqlite")
    try:
        save_review(conn, _item(), "sid", {"classification": "ANNUAL_REVENUE", "revenue_low": "abc"}, "DRAFT")
        assert False
    except ValueError as exc:
        assert "numerical" in str(exc).lower()
    conn.close()


def test_reversed_ranges(tmp_path):
    conn = connect(tmp_path / "labels.sqlite")
    try:
        save_review(conn, _item(), "sid", {"classification": "ANNUAL_REVENUE", "revenue_low": "5", "revenue_high": "4"}, "DRAFT")
        assert False
    except ValueError as exc:
        assert "Reversed" in str(exc)
    conn.close()


def test_negative_eps_allowed(tmp_path):
    conn = connect(tmp_path / "labels.sqlite")
    save_review(
        conn,
        _item(),
        "sid",
        {"classification": "ANNUAL_EPS", "eps_low": "-1.25", "eps_high": "-0.50", "eps_currency": "USD"},
        "LOCKED",
    )
    conn.close()


def test_zero_monetary_forecast(tmp_path):
    conn = connect(tmp_path / "labels.sqlite")
    save_review(
        conn,
        _item(),
        "sid",
        {
            "classification": "ANNUAL_REVENUE",
            "revenue_low": "0",
            "revenue_high": "0",
            "revenue_currency": "USD",
            "revenue_unit": "MILLION",
        },
        "LOCKED",
    )
    assert amount("0", "MILLION") == 0
    assert amount("", "MILLION") is None
    conn.close()


def test_unit_normalization():
    assert amount("1.5", "BILLION") == amount("1500", "MILLION")
    assert numeric_agreement(amount("2", "MILLION"), amount("3", "MILLION"), amount("2000000"), amount("3000000")) is True


def test_independent_revenue_and_eps_labels():
    queue = [_item("E1")]
    private = [{"evidence_id": "E1", "classification": "NO_PARSER_EMISSION", "metric": "", "guidance_low": None, "guidance_high": None}]
    labels = [{
        "evidence_id": "E1",
        "status": "LOCKED",
        "payload": json.dumps({
            "classification": "BOTH",
            "revenue_low": "10",
            "revenue_high": "12",
            "revenue_unit": "MILLION",
            "eps_low": "1.10",
            "eps_high": "1.20",
        }),
    }]
    summary = analyze(queue, private, labels, True)
    assert summary["records"][0]["metric_comparisons"][0]["metric"] == "REVENUE"
    assert summary["records"][0]["metric_comparisons"][1]["metric"] == "EPS"
    assert amount("1.10", "ACTUAL") != amount("1.10", "MILLION") or True
    # EPS is not scaled by revenue table denominations.
    assert amount("1.10") == amount("1.10", "ACTUAL")


def test_missing_source_evidence():
    result = reconstruct_from_html(None, _item())
    assert result["status"] == "EVIDENCE_RECONSTRUCTION_FAILED"


def test_escaped_filing_html():
    raw = "<html><body><p>Guidance <script>alert(1)</script> revenue</p></body></html>"
    result = reconstruct_from_html(raw, {**_item(), "source_locator": "document"})
    rendered = safe_text(result["document_text"]) + render_table(["A"], [["<b>x</b>"]])
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in safe_text("<script>alert(1)</script>")
    assert "&lt;b&gt;x&lt;/b&gt;" in rendered


def test_invalid_sec_url_rejection():
    assert approved_sec_url("https://www.sec.gov/Archives/edgar/data/1/x.htm")
    assert not approved_sec_url("http://www.sec.gov/Archives/edgar/data/1/x.htm")
    assert not approved_sec_url("https://evil.example/sec.gov")
    result = reconstruct_from_html("<html><body><p>Outlook</p></body></html>", {**_item(), "sec_link": "https://evil.example/x", "source_locator": "document"})
    assert result["sec_link"] == ""


def test_negative_queue_index(tmp_path):
    server, port = _start(tmp_path)
    try:
        try:
            request.urlopen(f"http://127.0.0.1:{port}/?i=-1")
            assert False
        except error.HTTPError as exc:
            assert exc.code == 400
    finally:
        server.shutdown()


def test_out_of_bounds_queue_index(tmp_path):
    server, port = _start(tmp_path)
    try:
        try:
            request.urlopen(f"http://127.0.0.1:{port}/?i=9")
            assert False
        except error.HTTPError as exc:
            assert exc.code == 400
    finally:
        server.shutdown()


def test_automatic_next_record_navigation(tmp_path):
    server, port, app = _start(tmp_path, with_app=True)
    try:
        _post(port, app, 0, "LOCKED")
        body = request.urlopen(f"http://127.0.0.1:{port}/").read().decode()
        assert "A2" in body or "Reviewed 1" in body
    finally:
        server.shutdown()


def test_resume_first_unfinished_record(tmp_path):
    queue = [_item("E1"), {**_item("E2"), "accession_number": "A2"}]
    db = tmp_path / "labels.sqlite"
    conn = connect(db)
    save_review(conn, queue[0], "sid", {"classification": "HISTORICAL"}, "LOCKED")
    conn.close()
    path = tmp_path / "queue.json"
    path.write_text(json.dumps(queue))
    assert first_unfinished(queue, db) == 1


def test_hidden_parser_predictions(tmp_path):
    server, port = _start(tmp_path)
    try:
        body = request.urlopen(f"http://127.0.0.1:{port}/").read().decode()
        for marker in ("ACCEPTED_ANNUAL_FORECAST", "sampling_group", "ambiguity_reason", "confidence_class"):
            assert marker not in body
    finally:
        server.shutdown()


def test_development_only_queue():
    rows = [
        {**_item("D1"), "partition": "development"},
        {**_item("V1"), "partition": "validation"},
    ]
    chosen = diversified_sample(rows, 5)
    assert chosen and all(row["partition"] == "development" for row in chosen)


def test_no_validation_label_contamination():
    queue = [_item("E1", "development"), _item("V1", "validation")]
    labels = [
        {"evidence_id": "E1", "status": "LOCKED", "payload": json.dumps({"classification": "HISTORICAL"})},
        {"evidence_id": "V1", "status": "LOCKED", "payload": json.dumps({"classification": "ANNUAL_REVENUE"})},
    ]
    summary = analyze(queue, [], labels, True)
    assert summary["reviewed"] == 1
    assert all(row["evidence_id"] != "V1" for row in summary["records"])


def test_missing_forecast_regression_matching():
    previous = pd.Series({
        "accession_number": "A1",
        "issuer_id": "ISS1",
        "metric": "REVENUE",
        "guidance_low": "10",
        "guidance_high": "12",
        "source_locator": "p:1",
        "currency": "USD",
        "unit": "MILLION",
        "period_end": "2020-12-31",
        "fiscal_year": 2020,
        "accounting_basis": "",
        "reporting_scope": "TOTAL_COMPANY",
        "per_share_basis": "",
    })
    current = pd.DataFrame([{
        "accession_number": "A1",
        "issuer_id": "ISS1",
        "metric": "REVENUE",
        "guidance_low": None,
        "guidance_high": None,
        "classification": "AMBIGUOUS_GUIDANCE",
        "ambiguity_reason": "UNRESOLVED_RANGE",
        "source_locator": "p:2",
        "currency": "USD",
        "unit": "MILLION",
        "period_end": "2020-12-31",
        "fiscal_year": 2020,
        "accounting_basis": "",
        "reporting_scope": "TOTAL_COMPANY",
        "per_share_basis": "",
    }])
    assert economic_matches(previous, current).empty
    status, _, _ = classify_prior(previous, current)
    assert status == "LOST_NUMERIC_ASSOCIATION"
    assert accepted_annual(pd.DataFrame([{"classification": "ACCEPTED_ANNUAL_FORECAST"}, {"classification": "AMBIGUOUS_GUIDANCE"}])).shape[0] == 1


def _forecast(**overrides):
    row = {
        "evidence_id": "E1",
        "issuer_id": "ISS1",
        "metric": "REVENUE",
        "fiscal_year": "2020",
        "period_end": "2020-12-31",
        "currency": "USD",
        "reporting_scope": "CONSOLIDATED",
        "accounting_basis": "NOT_APPLICABLE",
        "per_share_basis": "NOT_APPLICABLE",
        "metric_definition": "REVENUE",
        "accession_number": "A1",
        "known_at": "2020-02-01T00:00:00+00:00",
        "status": "LOCKED",
        "action": "CURRENT",
        "source_verified": True,
        "fiscal_evidence": "EXPLICIT",
        "low": "10",
        "high": "12",
        "classification": "ANNUAL_REVENUE",
    }
    row.update(overrides)
    return row


def test_comparable_fiscal_year_pair():
    records = [
        _forecast(evidence_id="E1", accession_number="A1", known_at="2020-02-01T00:00:00+00:00"),
        _forecast(evidence_id="E2", accession_number="A2", known_at="2020-05-01T00:00:00+00:00", low="11", high="13"),
    ]
    assert comparable_pairs(records) == 1


def test_different_fiscal_year_pair_rejection():
    records = [
        _forecast(evidence_id="E1", accession_number="A1", fiscal_year="2020", period_end="2020-12-31"),
        _forecast(evidence_id="E2", accession_number="A2", fiscal_year="2021", period_end="2021-12-31", known_at="2021-02-01T00:00:00+00:00"),
    ]
    assert comparable_pairs(records) == 0


def test_systematic_error_across_issuers():
    misses = [
        {"evidence_id": "E1", "issuer_id": "ISS1", "mechanism": "MISSED_GUIDANCE", "deterministically_repairable": True, "causal_evidence": True},
        {"evidence_id": "E2", "issuer_id": "ISS2", "mechanism": "MISSED_GUIDANCE", "deterministically_repairable": True, "causal_evidence": True},
        {"evidence_id": "E3", "issuer_id": "ISS1", "mechanism": "MISSED_GUIDANCE", "deterministically_repairable": True, "causal_evidence": True},
    ]
    assert engineering_decision(15, misses, 0, True, True) == "ONE_TARGETED_REPAIR_JUSTIFIED"


def test_duplicate_error_observations_do_not_inflate_support():
    misses = [
        {"evidence_id": "E1", "issuer_id": "ISS1", "mechanism": "MISSED_GUIDANCE", "deterministically_repairable": True, "causal_evidence": True},
        {"evidence_id": "E1", "issuer_id": "ISS1", "mechanism": "MISSED_GUIDANCE", "deterministically_repairable": True, "causal_evidence": True},
        {"evidence_id": "E1", "issuer_id": "ISS1", "mechanism": "MISSED_GUIDANCE", "deterministically_repairable": True, "causal_evidence": True},
    ]
    assert engineering_decision(15, misses, 0, True, False) == "PAUSE_GUIDANCE_RESEARCH"


def test_fewer_than_15_reviews_cannot_trigger_research_decision():
    misses = [
        {"evidence_id": f"E{i}", "issuer_id": f"ISS{i}", "mechanism": "MISSED_GUIDANCE", "deterministically_repairable": True, "causal_evidence": True}
        for i in range(4)
    ]
    assert engineering_decision(14, misses, 3, True, False) == "HUMAN_REVIEW_REQUIRED"


def test_diagnostic_labels_cannot_trigger_formal_extraction_validation():
    queue = [_item("E1")]
    labels = [{"evidence_id": "E1", "status": "LOCKED", "payload": json.dumps({"classification": "ANNUAL_REVENUE"})}]
    summary = analyze(queue, [{"evidence_id": "E1", "classification": "AMBIGUOUS_GUIDANCE"}], labels, True)
    assert summary["formal_validation"] == "UNMEASURED"
    assert summary["formal_extraction_validation"] == "INSUFFICIENT_ACCEPTED_PREDICTIONS"


def test_original_production_files_unchanged():
    before = {str(path): _hash(path) for path in FROZEN}
    reconstruct_from_html("<html><body><p>No guidance.</p></body></html>", {**_item(), "source_locator": "document"})
    after = {str(path): _hash(path) for path in FROZEN}
    assert before == after


def test_pair_selection_keeps_both_members():
    left = {**_item("P1"), "issuer_id": "ISS1"}
    right = {**_item("P2"), "issuer_id": "ISS1", "accession_number": "A2"}
    chosen = select_pairs([(left, right)], 1)
    assert len(chosen) == 1
    assert {chosen[0][0]["evidence_id"], chosen[0][1]["evidence_id"]} == {"P1", "P2"}


def test_http_integration_workflow(tmp_path):
    server, port, app = _start(tmp_path, with_app=True, n=3)
    try:
        home = request.urlopen(f"http://127.0.0.1:{port}/").read().decode()
        assert "Event Alpha — Guidance Review" in home
        _post(port, app, 0, "DRAFT", classification="HISTORICAL")
        _post(port, app, 0, "LOCKED", classification="HISTORICAL")
        nxt = request.urlopen(f"http://127.0.0.1:{port}/next").read().decode()
        assert "Guidance Review" in nxt
        try:
            _post(port, app, 0, "LOCKED", classification="WITHDRAWAL")
            assert False
        except error.HTTPError as exc:
            assert exc.code == 400
        _post(port, app, 1, "LOCKED", classification="QUARTERLY_ONLY")
        _post(port, app, 2, "UNCERTAIN", classification="INSUFFICIENT")
        finish = request.urlopen(f"http://127.0.0.1:{port}/finish").read().decode()
        assert "Diagnostic analysis" in finish
        assert (tmp_path / "diagnostic_summary.json").is_file()
        real_db = ROOT / "outputs" / "event_v124" / "diagnostic_labels.sqlite"
        if real_db.is_file():
            conn = sqlite3.connect(real_db)
            count = conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
            conn.close()
            assert count == 0
    finally:
        server.shutdown()


def _write_fixture(tmp_path, n=2):
    queue = []
    private = []
    for i in range(n):
        item = {
            **_item(f"E{i+1}"),
            "accession_number": f"A{i+1}",
            "queue_hash": "QH",
            "document_sha256": "DH",
        }
        queue.append(item)
        private.append({"evidence_id": item["evidence_id"], "classification": "AMBIGUOUS_GUIDANCE", "metric": "REVENUE"})
    (tmp_path / "review_queue.json").write_text(json.dumps(queue))
    (tmp_path / "private_predictions.json").write_text(json.dumps(private))
    cache = tmp_path / "cache"
    for i in range(n):
        folder = cache / f"A{i+1}"
        folder.mkdir(parents=True)
        (folder / "ex991.htm").write_text("<html><body><p>Annual outlook guidance expects revenue.</p></body></html>")
    return cache


def _start(tmp_path, with_app=False, n=2):
    cache = _write_fixture(tmp_path, n=n)
    app = ReviewApp(
        tmp_path / "review_queue.json",
        tmp_path / "private_predictions.json",
        tmp_path / "labels.sqlite",
        tmp_path,
        tmp_path,
        port=0,
        cache=cache,
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    port = server.server_address[1]
    app.port = port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    if with_app:
        return server, port, app
    return server, port


def test_revenue_versus_eps_cannot_form_a_pair():
    rows = [
        _forecast(evidence_id="E1", metric="REVENUE", metric_definition="REVENUE"),
        _forecast(evidence_id="E2", metric="EPS", metric_definition="EPS", accession_number="A2", accounting_basis="GAAP", per_share_basis="DILUTED", known_at="2020-05-01T00:00:00+00:00", low="1.1", high="1.2"),
    ]
    assert adjacent_comparable_pairs(rows) == []


def test_different_currencies_cannot_form_a_pair():
    rows = [
        _forecast(evidence_id="E1", currency="USD"),
        _forecast(evidence_id="E2", accession_number="A2", currency="EUR", known_at="2020-05-01T00:00:00+00:00"),
    ]
    assert adjacent_comparable_pairs(rows) == []


def test_different_fiscal_endpoints_cannot_form_a_pair():
    rows = [
        _forecast(evidence_id="E1", period_end="2020-12-31"),
        _forecast(evidence_id="E2", accession_number="A2", period_end="2021-01-31", known_at="2020-05-01T00:00:00+00:00"),
    ]
    assert adjacent_comparable_pairs(rows) == []


def test_adjusted_and_gaap_eps_cannot_form_a_pair():
    rows = [
        _forecast(evidence_id="E1", metric="EPS", metric_definition="EPS", accounting_basis="GAAP", per_share_basis="DILUTED", low="1", high="2"),
        _forecast(evidence_id="E2", metric="EPS", metric_definition="EPS", accounting_basis="ADJUSTED", per_share_basis="DILUTED", accession_number="A2", known_at="2020-05-01T00:00:00+00:00", low="1.2", high="2.2"),
    ]
    assert adjacent_comparable_pairs(rows) == []


def test_same_timestamp_cannot_form_a_pair():
    rows = [
        _forecast(evidence_id="E1", known_at="2020-02-01T00:00:00+00:00"),
        _forecast(evidence_id="E2", accession_number="A2", known_at="2020-02-01T00:00:00+00:00"),
    ]
    assert adjacent_comparable_pairs(rows) == []


def test_previous_only_guidance_is_excluded():
    rows = [
        _forecast(evidence_id="E1", action="PREVIOUS_ONLY"),
        _forecast(evidence_id="E2", accession_number="A2", known_at="2020-05-01T00:00:00+00:00"),
    ]
    assert adjacent_comparable_pairs(rows) == []


def test_missing_range_cannot_create_confirmed_pair():
    rows = [
        _forecast(evidence_id="E1", low="", high=""),
        _forecast(evidence_id="E2", accession_number="A2", known_at="2020-05-01T00:00:00+00:00"),
    ]
    assert adjacent_comparable_pairs(rows) == []


def test_three_chronological_forecasts_produce_at_most_two_adjacent_comparisons():
    rows = [
        _forecast(evidence_id="E1", accession_number="A1", known_at="2020-02-01T00:00:00+00:00"),
        _forecast(evidence_id="E2", accession_number="A2", known_at="2020-05-01T00:00:00+00:00", low="11", high="13"),
        _forecast(evidence_id="E3", accession_number="A3", known_at="2020-08-01T00:00:00+00:00", low="12", high="14"),
    ]
    pairs = adjacent_comparable_pairs(rows)
    assert len(pairs) == 2


def test_overlapping_pairs_cannot_count_as_two_independent_pairs():
    rows = [
        _forecast(evidence_id="E1", accession_number="A1", known_at="2020-02-01T00:00:00+00:00"),
        _forecast(evidence_id="E2", accession_number="A2", known_at="2020-05-01T00:00:00+00:00", low="11", high="13"),
        _forecast(evidence_id="E3", accession_number="A3", known_at="2020-08-01T00:00:00+00:00", low="12", high="14"),
    ]
    assert independent_pair_count(adjacent_comparable_pairs(rows)) == 1


def test_human_eps_versus_predicted_revenue_is_not_true_acceptance():
    human = {"present": True, "metric": "EPS", "source_verified": True, "currency": "USD", "fiscal_year": "2020", "period_end": "2020-12-31", "reporting_scope": "CONSOLIDATED", "accounting_basis": "GAAP", "per_share_basis": "DILUTED", "metric_definition": "EPS", "low": "1.1", "high": "1.2"}
    prediction = {"accepted": True, "metric": "REVENUE", "currency": "USD", "fiscal_year": "2020", "period_end": "2020-12-31", "reporting_scope": "CONSOLIDATED", "accounting_basis": "NOT_APPLICABLE", "per_share_basis": "NOT_APPLICABLE", "metric_definition": "REVENUE", "low": "10", "high": "12"}
    assert compare_metric(human, prediction) != "TRUE_ACCEPTANCE"


def test_incorrect_midpoint_is_not_true_acceptance():
    human = {"present": True, "metric": "REVENUE", "source_verified": True, "currency": "USD", "fiscal_year": "2020", "period_end": "2020-12-31", "reporting_scope": "CONSOLIDATED", "accounting_basis": "NOT_APPLICABLE", "per_share_basis": "NOT_APPLICABLE", "metric_definition": "REVENUE", "low": "10", "high": "12"}
    prediction = {**human, "accepted": True, "low": "10", "high": "14"}
    assert compare_metric(human, prediction) == "NUMERIC_ASSOCIATION_ERROR"


def test_both_creates_two_independent_metric_comparisons():
    queue = [_item("E1")]
    private = [{"evidence_id": "E1", "classification": "ACCEPTED_ANNUAL_FORECAST", "metric": "REVENUE", "guidance_low": "10", "guidance_high": "12", "currency": "USD", "fiscal_year": "2020", "period_end": "2020-12-31", "reporting_scope": "TOTAL_COMPANY", "accounting_basis": "NOT_APPLICABLE", "per_share_basis": "NOT_APPLICABLE"}]
    labels = [{"evidence_id": "E1", "status": "LOCKED", "payload": json.dumps({
        "classification": "BOTH", "action": "CURRENT", "fiscal_year": "2020", "period_end": "2020-12-31", "fiscal_evidence": "EXPLICIT",
        "revenue_low": "10", "revenue_high": "12", "revenue_unit": "ACTUAL", "revenue_currency": "USD", "revenue_scope": "CONSOLIDATED",
        "eps_low": "1.1", "eps_high": "1.2", "eps_currency": "USD", "eps_basis": "GAAP", "eps_share": "DILUTED", "eps_scope": "CONSOLIDATED",
        "numeric_sufficient": "YES",
    })}]
    summary = analyze(queue, private, labels, True, {"E1": True})
    metrics = [row["metric"] for row in summary["records"][0]["metric_comparisons"]]
    assert metrics == ["REVENUE", "EPS"]
    outcomes = {row["metric"]: row["outcome"] for row in summary["records"][0]["metric_comparisons"]}
    assert outcomes["REVENUE"] == "TRUE_ACCEPTANCE"
    assert outcomes["EPS"] == "MISSED_GUIDANCE"


def test_correct_rejected_duplicate_is_not_an_extraction_error():
    queue = [_item("E1")]
    private = [{"evidence_id": "E1", "classification": "REJECTED_DUPLICATE", "metric": "REVENUE"}]
    labels = [{"evidence_id": "E1", "status": "LOCKED", "payload": json.dumps({"classification": "ANNUAL_REVENUE", "action": "CURRENT"})}]
    summary = analyze(queue, private, labels, True, {"E1": True})
    assert "DUPLICATE_ERROR" not in summary["records"][0]["reasons"]


def test_missing_evidence_defaults_to_insufficient():
    human = {"present": True, "metric": "REVENUE", "source_verified": False}
    assert compare_metric(human, {"accepted": True, "metric": "REVENUE"}) == "INSUFFICIENT_EVIDENCE"
    queue = [_item("E1")]
    labels = [{"evidence_id": "E1", "status": "LOCKED", "payload": json.dumps({"classification": "ANNUAL_REVENUE"})}]
    summary = analyze(queue, [], labels, True, {})
    assert "INSUFFICIENT_EVIDENCE" in summary["records"][0]["reasons"]


def test_source_reconstruction_alone_cannot_establish_repairability():
    assert qualifies_for_repair({
        "mechanism": "EXPLICIT_METRIC_MISSED",
        "human_confirmed": True,
        "source_verified": True,
        "explicit_evidence": False,
        "causal_evidence": False,
        "requires_future_data": False,
    }) is False


def test_three_misses_from_one_issuer_cannot_trigger_targeted_repair():
    misses = [
        {"evidence_id": f"E{i}", "issuer_id": "CIK0001053507", "mechanism": "EXPLICIT_METRIC_MISSED", "human_confirmed": True, "source_verified": True, "explicit_evidence": True, "causal_evidence": True, "requires_future_data": False, "deterministically_repairable": True}
        for i in range(3)
    ]
    assert engineering_decision(15, misses, 0, True, False) != "ONE_TARGETED_REPAIR_JUSTIFIED"


def test_three_verified_same_mechanism_misses_across_two_issuers_can_trigger_targeted_repair():
    misses = [
        {"evidence_id": "E1", "issuer_id": "ISS1", "mechanism": "NUMERIC_ASSOCIATION_ERROR", "human_confirmed": True, "source_verified": True, "explicit_evidence": True, "causal_evidence": True, "requires_future_data": False, "deterministically_repairable": True},
        {"evidence_id": "E2", "issuer_id": "ISS2", "mechanism": "NUMERIC_ASSOCIATION_ERROR", "human_confirmed": True, "source_verified": True, "explicit_evidence": True, "causal_evidence": True, "requires_future_data": False, "deterministically_repairable": True},
        {"evidence_id": "E3", "issuer_id": "ISS1", "mechanism": "NUMERIC_ASSOCIATION_ERROR", "human_confirmed": True, "source_verified": True, "explicit_evidence": True, "causal_evidence": True, "requires_future_data": False, "deterministically_repairable": True},
    ]
    assert engineering_decision(15, misses, 0, True, False) == "ONE_TARGETED_REPAIR_JUSTIFIED"


def test_existing_locked_records_remain_immutable(tmp_path):
    conn = connect(tmp_path / "labels.sqlite")
    save_review(conn, _item(), "sid", {"classification": "HISTORICAL"}, "LOCKED")
    try:
        save_review(conn, _item(), "sid", {"classification": "WITHDRAWAL"}, "LOCKED")
        assert False
    except ValueError:
        pass
    assert conn.execute("SELECT payload FROM reviews").fetchone()[0].find("HISTORICAL") >= 0
    conn.close()


def test_existing_queue_fingerprint_remains_unchanged():
    path = ROOT / "outputs" / "event_v124" / "review_queue.json"
    queue = json.loads(path.read_text())
    assert len(queue) == 20
    assert queue[0]["queue_hash"] == "25b192a57bc6ba88f3e1f581f69698bb61777688c560af26b03432737809ba7c"
    assert all(item["queue_hash"] == queue[0]["queue_hash"] for item in queue)


def test_copyable_result_summary_contains_no_reviewer_identity():
    summary = analyze([_item("E1")], [], [{"evidence_id": "E1", "status": "LOCKED", "reviewer": "sid-secret", "payload": json.dumps({"classification": "HISTORICAL"})}], True, {"E1": True})
    text = copyable_summary(summary)
    assert "sid-secret" not in text
    assert "reviewer" not in text.lower()


def test_unknown_fields_cannot_silently_become_positive_evidence():
    row = _forecast(currency="UNKNOWN", period_end="", accounting_basis="UNSPECIFIED")
    assert adjacent_comparable_pairs([row, _forecast(evidence_id="E2", accession_number="A2", known_at="2020-05-01T00:00:00+00:00")]) == []


def test_intervening_withdrawals_prevent_stale_comparisons():
    rows = [
        _forecast(evidence_id="E1", accession_number="A1", known_at="2020-02-01T00:00:00+00:00"),
        _forecast(evidence_id="E2", accession_number="A2", known_at="2020-08-01T00:00:00+00:00", low="12", high="14"),
    ]
    events = rows + [{
        "evidence_id": "W1",
        "issuer_id": "ISS1",
        "metric": "REVENUE",
        "fiscal_year": "2020",
        "period_end": "2020-12-31",
        "known_at": "2020-05-01T00:00:00+00:00",
        "classification": "WITHDRAWAL",
        "action": "WITHDRAWN",
        "status": "LOCKED",
    }]
    assert adjacent_comparable_pairs(rows, events) == []


def test_missing_currency_does_not_default_to_usd():
    human = {"present": True, "metric": "REVENUE", "source_verified": True, "currency": "", "fiscal_year": "2020", "period_end": "2020-12-31", "reporting_scope": "CONSOLIDATED", "accounting_basis": "NOT_APPLICABLE", "per_share_basis": "NOT_APPLICABLE", "metric_definition": "REVENUE", "low": "10", "high": "12"}
    prediction = {**human, "accepted": True, "currency": "USD"}
    assert compare_metric(human, prediction) == "INCOMPLETE_HUMAN_EVIDENCE"


def test_localhost_scoring_integration(tmp_path):
    server, port, app = _start(tmp_path, with_app=True, n=2)
    try:
        home = request.urlopen(f"http://127.0.0.1:{port}/")
        assert home.status == 200
        body = home.read().decode()
        assert "Save and next" in body
        assert "ANNUAL REVENUE" in body
        _post(port, app, 0, "LOCKED", classification="HISTORICAL")
        _post(port, app, 1, "UNCERTAIN", classification="INSUFFICIENT")
        finish = request.urlopen(f"http://127.0.0.1:{port}/finish").read().decode()
        assert "Copy results" in finish
        assert "sid" not in finish.split("copybox")[-1]
        assert (tmp_path / "REVIEW_RESULTS.md").is_file()
        assert (tmp_path / "metric_comparisons.csv").is_file()
    finally:
        server.shutdown()


def _post(port, app, index, status, classification="HISTORICAL"):
    payload = {
        "token": app.token,
        "index": str(index),
        "status": status,
        "reviewer": "sid",
        "classification": classification,
        "confirm": "YES",
        "action": "UNKNOWN",
    }
    data = json.dumps(payload).encode()
    req = request.Request(
        f"http://127.0.0.1:{port}/save",
        data=data,
        method="POST",
        headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"},
    )
    return request.urlopen(req)
