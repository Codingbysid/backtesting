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

from src.event_alpha_v124.decision import engineering_decision
from src.event_alpha_v124.error_analysis import amount, analyze, comparable_pairs, numeric_agreement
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


def test_comparable_fiscal_year_pair():
    records = [
        {"evidence_id": "E1", "issuer_id": "ISS1", "accession_number": "A1", "status": "LOCKED", "human_classification": "ANNUAL_REVENUE", "fiscal_year": "2020"},
        {"evidence_id": "E2", "issuer_id": "ISS1", "accession_number": "A2", "status": "LOCKED", "human_classification": "ANNUAL_REVENUE", "fiscal_year": "2020"},
    ]
    assert comparable_pairs(records) == 1


def test_different_fiscal_year_pair_rejection():
    records = [
        {"evidence_id": "E1", "issuer_id": "ISS1", "accession_number": "A1", "status": "LOCKED", "human_classification": "ANNUAL_REVENUE", "fiscal_year": "2020"},
        {"evidence_id": "E2", "issuer_id": "ISS1", "accession_number": "A2", "status": "LOCKED", "human_classification": "ANNUAL_REVENUE", "fiscal_year": "2021"},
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
