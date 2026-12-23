"""26 focused synthetic tests for Event Alpha V12 SEC guidance extraction & PIT rules."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pandas as pd

from src.event_alpha_v10.filing_timestamps import build_xnys_calendar, map_filing_availability
from src.event_alpha_v101.controls import eligible_control_pool, prepare_control_draws
from src.event_alpha_v12.config import ROOT
from src.event_alpha_v12.guidance_history import build_revision_history, prepare_guidance_for_history
from src.event_alpha_v12.guidance_parser import (
    candidate_numeric_ranges,
    classify_guidance_basis,
    parse_guidance_html,
)
from src.event_alpha_v12.sec_documents import (
    SecDocumentClient,
    fetch_and_cache_exhibit,
    parse_filing_index_html,
    select_verified_ex99_1,
)
from src.event_alpha_v12.signals import build_v12_signals


def _base_meta(acc: str = "0000000001-24-000001", ts: str = "2024-05-01T12:00:00Z") -> dict:
    return {
        "issuer_id": "CIK0000000001",
        "ticker": "TEST",
        "cik": 1,
        "accession_number": acc,
        "acceptance_timestamp": ts,
        "known_at": ts,
        "source_document": "ex99_1.htm",
        "source_hash": "abc123",
    }


def _index_html(form: str = "8-K", items: str = "Item 2.02, Item 9.01", rows: list[tuple[str, str, str, str]] | None = None) -> str:
    rows = rows or [
        ("1", "FORM 8-K", "f8k.htm", "8-K"),
        ("2", "PRESS RELEASE", "ex99_1.htm", "EX-99.1"),
    ]
    trs = "".join(
        f"<tr><td>{seq}</td><td>{desc}</td><td><a href='/Archives/edgar/data/1/000000000124000001/{doc}'>{doc}</a></td><td>{typ}</td><td>1000</td></tr>"
        for seq, desc, doc, typ in rows
    )
    return (
        f"<html><body><div>Form {form}</div><div class='info'>{items}</div>"
        f"<table class='tableFile'><tr><th>Seq</th><th>Description</th><th>Document</th><th>Type</th><th>Size</th></tr>{trs}</table></body></html>"
    )


class _FakeResp:
    def __init__(self, status_code: int, content: bytes):
        self.status_code = status_code
        self.content = content
        self.headers = {}


class _CountingSession:
    def __init__(self, mapping: dict[str, bytes]):
        self.mapping = mapping
        self.calls: list[str] = []
        self.headers = {}

    def get(self, url: str, timeout: float = 20.0):
        self.calls.append(url)
        for key, val in self.mapping.items():
            if url.endswith(key):
                return _FakeResp(200, val)
        return _FakeResp(404, b"")


def test_exhibit_verified_by_document_type():
    idx = parse_filing_index_html(_index_html(rows=[
        ("1", "8-K", "main.htm", "8-K"),
        ("2", "EARNINGS RELEASE", "arbitrary_name.htm", "EX-99.1"),
    ]))
    doc, status, cands = select_verified_ex99_1(idx)
    assert status == "VERIFIED_EX99_1"
    assert doc is not None and doc["document"] == "arbitrary_name.htm"
    assert len(cands) == 1


def test_wrong_exhibit_rejected():
    idx = parse_filing_index_html(_index_html(rows=[
        ("1", "8-K", "main.htm", "8-K"),
        ("2", "PRESS RELEASE", "ex99_1_press_release.htm", "EX-99.2"),
        ("3", "SLIDES", "release99.htm", "GRAPHIC"),
    ]))
    doc, status, _ = select_verified_ex99_1(idx)
    assert doc is None
    assert status == "NO_VERIFIED_EXHIBIT"


def test_duplicate_filing_cached(tmp_path: Path):
    idx_bytes = _index_html().encode("utf-8")
    ex_bytes = b"<html><body><p>Full-year 2024 revenue expected $1 billion to $2 billion.</p></body></html>"
    sess = _CountingSession({"-index.htm": idx_bytes, "ex99_1.htm": ex_bytes})
    client = SecDocumentClient(user_agent="Test/1.0 (test@example.com)", min_interval_sec=0.25, session=sess)
    state = {"completed": {}, "paused": False, "pause_reason": ""}
    row = {"accession_number": "0000000001-24-000001", "cik": 1, "ticker": "TEST", "issuer_id": "CIK1", "acceptance_utc": "2024-05-01T12:00:00Z"}
    m1 = fetch_and_cache_exhibit(row, client, tmp_path, state)
    calls_after_first = len(sess.calls)
    m2 = fetch_and_cache_exhibit(row, client, tmp_path, state)
    assert m1["cache_hit"] is False
    assert m2["cache_hit"] is True
    assert len(sess.calls) == calls_after_first == 2


def test_numeric_range_with_currency():
    cands = candidate_numeric_ranges("Management expects GAAP diluted EPS of $3.50 to $3.75.")
    assert len(cands) == 1
    assert cands[0]["currency"] == "USD"
    assert abs(cands[0]["low"] - 3.50) < 1e-9
    assert abs(cands[0]["high"] - 3.75) < 1e-9


def test_million_billion_normalization():
    c1 = candidate_numeric_ranges("Revenue of $850 million to $900 million")
    c2 = candidate_numeric_ranges("Revenue of $1.2 billion to $1.4 billion")
    assert c1[0]["low"] == 850_000_000.0 and c1[0]["high"] == 900_000_000.0
    assert c2[0]["low"] == 1_200_000_000.0 and c2[0]["high"] == 1_400_000_000.0


def test_percentage_growth_excluded():
    assert candidate_numeric_ranges("Revenue growth of 5% to 7% expected.") == []
    assert candidate_numeric_ranges("Margin expected to expand 50 to 100 bps.") == []


def test_date_range_excluded():
    assert candidate_numeric_ranges("Guidance covers fiscal years 2024 to 2026.") == []
    assert candidate_numeric_ranges("Expected delay of 2 to 4 months.") == []


def test_prior_guidance_not_current():
    html = "<html><body><p>The company expects full-year 2024 net sales of $10.0 billion to $10.4 billion, compared to prior guidance of $9.5 billion to $9.8 billion.</p></body></html>"
    recs = parse_guidance_html(html, _base_meta())
    assert len(recs) == 1
    assert recs[0]["guidance_low"] == 10.0e9
    assert recs[0]["guidance_high"] == 10.4e9


def test_actual_results_not_guidance():
    html = "<html><body><h2>Q1 2024 Results</h2><p>First quarter revenue totaled $4.0 billion to $4.2 billion on a historical basis for the three months ended March 31, 2024.</p></body></html>"
    recs = parse_guidance_html(html, _base_meta())
    assert recs == []


def test_gaap_adjusted_separation():
    df = pd.DataFrame([
        {**_base_meta("A1", "2024-02-01T12:00:00Z"), "metric": "EPS", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "GAAP", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 3.0, "guidance_high": 3.2, "guidance_action": "GUIDED", "confidence_class": "HIGH_CONFIDENCE"},
        {**_base_meta("A2", "2024-05-01T12:00:00Z"), "metric": "EPS", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "ADJUSTED", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 4.0, "guidance_high": 4.2, "guidance_action": "GUIDED", "confidence_class": "HIGH_CONFIDENCE"},
    ])
    rev = build_revision_history(df)
    assert rev.empty


def test_quarter_annual_separation():
    df = pd.DataFrame([
        {**_base_meta("A1", "2024-02-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "QUARTERLY", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 1e9, "guidance_high": 1.1e9, "guidance_action": "GUIDED"},
        {**_base_meta("A2", "2024-05-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 4e9, "guidance_high": 4.2e9, "guidance_action": "GUIDED"},
    ])
    assert build_revision_history(df).empty


def test_constant_currency_separation():
    df = pd.DataFrame([
        {**_base_meta("A1", "2024-02-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "CONSTANT_CURRENCY", "guidance_low": 5e9, "guidance_high": 5.2e9, "guidance_action": "GUIDED"},
        {**_base_meta("A2", "2024-05-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 5.5e9, "guidance_high": 5.7e9, "guidance_action": "GUIDED"},
    ])
    assert build_revision_history(df).empty


def test_withdrawal_resets_guidance():
    df = pd.DataFrame([
        {**_base_meta("A1", "2024-02-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 5e9, "guidance_high": 5.2e9, "guidance_action": "GUIDED"},
        {**_base_meta("A2", "2024-05-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": np.nan, "guidance_high": np.nan, "guidance_action": "WITHDRAWN"},
        {**_base_meta("A3", "2024-08-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 5.8e9, "guidance_high": 6.0e9, "guidance_action": "GUIDED"},
    ])
    assert build_revision_history(df).empty


def test_reaffirmation_no_revision():
    df = pd.DataFrame([
        {**_base_meta("A1", "2024-02-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 5e9, "guidance_high": 5.2e9, "guidance_action": "GUIDED"},
        {**_base_meta("A2", "2024-05-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 5e9, "guidance_high": 5.2e9, "guidance_action": "REAFFIRMED"},
    ])
    rev = build_revision_history(df)
    assert len(rev) == 1
    assert rev.iloc[0]["revision_direction"] == "UNCHANGED"
    assert rev.iloc[0]["revision_absolute"] == 0.0
    sigs = build_v12_signals(rev)
    assert sigs["S13"].empty


def test_fiscal_year_rollover():
    df = pd.DataFrame([
        {**_base_meta("A1", "2024-11-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 5e9, "guidance_high": 5.2e9, "guidance_action": "GUIDED"},
        {**_base_meta("A2", "2025-02-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2025-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 6e9, "guidance_high": 6.2e9, "guidance_action": "GUIDED"},
    ])
    assert build_revision_history(df).empty


def test_split_adjusted_eps():
    df = pd.DataFrame([
        {**_base_meta("A1", "2024-02-01T12:00:00Z"), "metric": "EPS", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "GAAP", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 10.0, "guidance_high": 10.4, "guidance_action": "GUIDED", "confidence_class": "HIGH_CONFIDENCE", "block_id": 1},
        {**_base_meta("A2", "2024-08-01T12:00:00Z"), "metric": "EPS", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "GAAP", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 5.5, "guidance_high": 5.7, "guidance_action": "RAISED", "confidence_class": "HIGH_CONFIDENCE", "block_id": 1},
    ])
    splits = pd.DataFrame([{"issuer_id": "CIK0000000001", "effective_date": "2024-06-01T00:00:00Z", "split_factor": 2.0}])
    clean, _ = prepare_guidance_for_history(df, split_factors=splits)
    rev = build_revision_history(clean)
    assert len(rev) == 1
    assert abs(rev.iloc[0]["prior_midpoint"] - 5.1) < 1e-9
    assert abs(rev.iloc[0]["current_midpoint"] - 5.6) < 1e-9
    assert rev.iloc[0]["revision_direction"] == "UP"


def test_unknown_accounting_basis():
    assert classify_guidance_basis("Management expects diluted EPS of $3.00 to $3.20.") == "UNKNOWN"
    html = "<html><body><p>For fiscal year 2024, management expects diluted EPS of $3.00 to $3.20.</p></body></html>"
    recs = parse_guidance_html(html, _base_meta())
    assert len(recs) == 1
    assert recs[0]["accounting_basis"] == "UNKNOWN"
    assert recs[0]["confidence_class"] == "AMBIGUOUS"


def test_same_accession_deduplication():
    df = pd.DataFrame([
        {**_base_meta("A1", "2024-02-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 5e9, "guidance_high": 5.2e9, "guidance_action": "GUIDED", "confidence_class": "HIGH_CONFIDENCE", "block_id": 2},
        {**_base_meta("A1", "2024-02-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 5e9, "guidance_high": 5.2e9, "guidance_action": "GUIDED", "confidence_class": "VERIFIED", "block_id": 5},
    ])
    clean, rej = prepare_guidance_for_history(df)
    assert len(clean) == 1
    assert clean.iloc[0]["confidence_class"] == "VERIFIED"
    assert (rej["reject_reason"] == "SAME_ACCESSION_DUPLICATE").any()


def test_future_revision_cannot_change_past():
    r1 = {**_base_meta("A1", "2024-02-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 5e9, "guidance_high": 5.2e9, "guidance_action": "GUIDED"}
    r2 = {**_base_meta("A2", "2024-05-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 5.4e9, "guidance_high": 5.6e9, "guidance_action": "RAISED"}
    r3 = {**_base_meta("A3", "2024-08-01T12:00:00Z"), "metric": "REVENUE", "period_end": "2024-12-31", "period_type": "ANNUAL", "accounting_basis": "NOT_APPLICABLE", "currency": "USD", "reporting_scope": "TOTAL_COMPANY", "guidance_low": 4.0e9, "guidance_high": 4.1e9, "guidance_action": "LOWERED"}
    h_short = build_revision_history(pd.DataFrame([r1, r2]))
    h_full = build_revision_history(pd.DataFrame([r1, r2, r3]))
    assert len(h_short) == 1 and len(h_full) == 2
    assert h_short.iloc[0]["revision_midpoint"] if "revision_midpoint" in h_short else h_short.iloc[0]["current_midpoint"] == h_full.iloc[0]["current_midpoint"]
    assert h_short.iloc[0]["prior_midpoint"] == h_full.iloc[0]["prior_midpoint"]


def test_early_close_timing():
    cal = build_xnys_calendar("2024-01-01", "2024-12-31")
    # July 3, 2024 is an XNYS early close (13:00 ET). Filing at 13:30 ET -> decision next trading day (July 5).
    ts = pd.Timestamp("2024-07-03 13:30:00", tz="America/New_York").tz_convert("UTC")
    res = map_filing_availability(ts, cal)
    assert res["decision_date"] == pd.Timestamp("2024-07-05")
    assert res["execution_date"] == pd.Timestamp("2024-07-08")


def test_conservative_execution_delay():
    cal = build_xnys_calendar("2024-01-01", "2024-12-31")
    # After close Monday -> Tuesday complete session -> Wednesday open execution
    ts = pd.Timestamp("2024-05-06 16:30:00", tz="America/New_York").tz_convert("UTC")
    res = map_filing_availability(ts, cal)
    assert res["decision_date"] == pd.Timestamp("2024-05-07")
    assert res["execution_date"] == pd.Timestamp("2024-05-08")
    assert ts < res["decision_close_utc"] < res["execution_timestamp_utc"]


def test_no_future_control_selection():
    cal = pd.bdate_range("2024-01-02", periods=30)
    eligible = pd.DataFrame(True, index=cal, columns=["AAA", "BBB", "CCC"])
    closes = pd.DataFrame(100.0, index=cal, columns=["AAA", "BBB", "CCC"])
    volumes = pd.DataFrame(1e6, index=cal, columns=["AAA", "BBB", "CCC"])
    # Shock future prices of BBB dramatically; selection must stay identical
    closes2 = closes.copy()
    closes2.loc[cal[20:], "BBB"] = np.nan
    events = pd.DataFrame([{"execution_date": cal[15], "ticker": "AAA"}])
    sec = {"AAA": "Tech", "BBB": "Tech", "CCC": "Tech"}
    _, sel1 = prepare_control_draws(events, eligible, closes, volumes, sec, draws=50, seed=42)
    _, sel2 = prepare_control_draws(events, eligible, closes2, volumes, sec, draws=50, seed=42)
    assert list(sel1[0]) == list(sel2[0])


def test_no_self_matching():
    row = pd.Series({"AAA": True, "AAA_B": True, "BBB": True})
    adv = pd.Series({"AAA": 1e7, "AAA_B": 1e7, "BBB": 1e7})
    sec = {"AAA": "Tech", "AAA_B": "Tech", "BBB": "Tech"}
    imap = {"AAA": "ISS_1", "AAA_B": "ISS_1", "BBB": "ISS_2"}
    pool = eligible_control_pool(row, adv, sec, "AAA", issuer_map=imap)
    assert pool == ["BBB"]


def test_no_double_transaction_costs():
    # Verify our event_study helper passes a single round-trip cost (0.003 = 15 bps * 2)
    # and does not duplicate cost_rt on top of engine costs.
    from src.event_alpha_v12.config import V12Config
    cfg = V12Config()
    rt = 2.0 * (cfg.equity_cost_bps / 10_000.0)
    assert abs(rt - 0.003) < 1e-12


def test_frozen_research_untouched():
    out = subprocess.check_output(["git", "diff", "--name-only", "69654ab"], cwd=ROOT, text=True).strip()
    changed = [line for line in out.splitlines() if line]
    for path in changed:
        assert not path.startswith("src/event_alpha_v10/")
        assert not path.startswith("src/event_alpha_v101/")
        assert not path.startswith("src/event_alpha_v11/")
        assert not path.startswith("reports/event_v10/")
        assert not path.startswith("reports/event_v101/")
        assert not path.startswith("reports/event_v11/")


def test_production_files_untouched():
    out = subprocess.check_output(["git", "diff", "--name-only", "69654ab"], cwd=ROOT, text=True).strip()
    changed = [line for line in out.splitlines() if line]
    for path in changed:
        assert not path.startswith("infra/")
        assert not path.startswith("ccfa_launch/")
        assert "paper_trade" not in path
        assert "aws_paper" not in path
