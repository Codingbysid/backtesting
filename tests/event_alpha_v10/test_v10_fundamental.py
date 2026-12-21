"""Comprehensive Event Alpha V10 tests covering all 33 Section 21 requirements."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.event_alpha_v72.cash import cash_and_benchmark_returns, cash_interest_amount
from src.event_alpha_v72.frequency import funded_equity_frequency
from src.event_alpha_v72.validation import comparable_sharpe
from src.event_alpha_v81.account import simulate_physical_book
from src.event_alpha_v10.accounting import combine_sleeve_targets
from src.event_alpha_v10.attribution import count_funded_equity_events, reconcile_v10_book
from src.event_alpha_v10.config import ROOT, V10Config
from src.event_alpha_v10.dashboard import build_dashboard
from src.event_alpha_v10.earnings_quality import earnings_quality
from src.event_alpha_v10.filing_timestamps import (
    build_xnys_calendar,
    facts_known_at,
    map_filing_availability,
    resolve_known_at_utc,
)
from src.event_alpha_v10.financial_statements import _reconstruct_single_issuer_vintage
from src.event_alpha_v10.fundamental_acceleration import acceleration_features
from src.event_alpha_v10.fundamental_features import (
    industry_percentile,
    industry_standardize,
    latest_cross_section_at,
)
from src.event_alpha_v10.historical_universe import members_at
from src.event_alpha_v10.security_master import apply_delisting_proceeds, map_issuer_identifier
from src.event_alpha_v10.statistics import paired_bootstrap_suite
from src.event_alpha_v10.working_capital import working_capital_features
from src.event_alpha_v10.xbrl_normalization import (
    discrete_quarter_flow,
    safe_ratio,
    trailing_four_quarters,
    validate_unit,
)
from src.event_alpha.risk import LotPlan


def _sample_facts() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "issuer_id": "CIK0000000001",
                "concept": "net_income",
                "period_start": "2020-01-01",
                "period_end": "2020-03-31",
                "unit": "USD",
                "scope": "consolidated",
                "accession_number": "0001-20-000001",
                "known_at": "2020-05-01T21:00:00Z",
                "val": 100.0,
            },
            {
                "issuer_id": "CIK0000000001",
                "concept": "net_income",
                "period_start": "2020-01-01",
                "period_end": "2020-03-31",
                "unit": "USD",
                "scope": "consolidated",
                "accession_number": "0001-21-000099",
                "known_at": "2021-05-01T21:00:00Z",
                "val": 150.0,  # Restatement a year later
            },
        ]
    )


def test_original_filing_version_preserved():
    f = _sample_facts()
    orig = facts_known_at(f, "2020-06-01T00:00:00Z")
    restated = facts_known_at(f, "2021-06-01T00:00:00Z")
    assert len(orig) == 1 and float(orig.iloc[0]["val"]) == 100.0
    assert len(restated) == 1 and float(restated.iloc[0]["val"]) == 150.0


def test_future_restatement_cannot_change_past():
    f = _sample_facts()
    before_only = f.iloc[:1].copy()
    assert float(facts_known_at(f, "2020-12-31T23:59:59Z").iloc[0]["val"]) == float(
        facts_known_at(before_only, "2020-12-31T23:59:59Z").iloc[0]["val"]
    )


def test_future_peer_filing_cannot_change_rank():
    snaps = pd.DataFrame(
        [
            {"issuer_id": f"CIK{i:010d}", "decision_date": "2020-05-05", "known_at": "2020-05-04T21:00:00Z",
             "accession_number": f"A{i}", "period_end": "2020-03-31", "industry": "Tech", "score": float(i)}
            for i in range(1, 12)
        ]
        + [
            {"issuer_id": "CIK0000000099", "decision_date": "2020-08-10", "known_at": "2020-08-09T21:00:00Z",
             "accession_number": "A99", "period_end": "2020-06-30", "industry": "Tech", "score": 9999.0}
        ]
    )
    cs_may = latest_cross_section_at(snaps, pd.Timestamp("2020-05-05"))
    cs_no_fut = latest_cross_section_at(snaps.iloc[:11], pd.Timestamp("2020-05-05"))
    pd.testing.assert_series_equal(
        industry_percentile(cs_may, "score"),
        industry_percentile(cs_no_fut, "score"),
    )


def test_no_period_end_information_leakage():
    cal = build_xnys_calendar("2020-01-01", "2020-06-30")
    known, is_exact = resolve_known_at_utc("2020-05-04T21:00:00Z", "2020-05-04")
    assert is_exact is True
    m = map_filing_availability(known, cal)
    assert m["decision_date"] > pd.Timestamp("2020-03-31")
    assert m["execution_date"] == pd.Timestamp("2020-05-06")


def test_acceptance_timestamp_causality():
    cal = build_xnys_calendar("2020-01-01", "2020-12-31")
    # Monday 2020-05-04 after close (17:00 ET = 21:00 UTC) -> decision Tuesday 05-05 -> exec Wednesday 05-06
    k_after, _ = resolve_known_at_utc("2020-05-04T21:00:00Z", "2020-05-04")
    m_after = map_filing_availability(k_after, cal)
    assert m_after["decision_date"] == pd.Timestamp("2020-05-05")
    assert m_after["execution_date"] == pd.Timestamp("2020-05-06")
    # Monday 2020-05-04 pre-open (08:00 ET = 12:00 UTC) -> decision Monday 05-04 -> exec Tuesday 05-05
    k_pre, _ = resolve_known_at_utc("2020-05-04T12:00:00Z", "2020-05-04")
    m_pre = map_filing_availability(k_pre, cal)
    assert m_pre["decision_date"] == pd.Timestamp("2020-05-04")
    assert m_pre["execution_date"] == pd.Timestamp("2020-05-05")


def test_early_close_handling():
    cal = build_xnys_calendar("2020-01-01", "2020-12-31")
    # Day after Thanksgiving 2020-11-27 closes at 13:00 ET (18:00 UTC).
    # Filing at 13:30 ET (18:30 UTC) is after close -> decision Monday 11-30 -> exec Tuesday 12-01.
    k, _ = resolve_known_at_utc("2020-11-27T18:30:00Z", "2020-11-27")
    m = map_filing_availability(k, cal)
    assert m["decision_date"] == pd.Timestamp("2020-11-30")
    assert m["execution_date"] == pd.Timestamp("2020-12-01")


def test_full_session_information_delay():
    cal = build_xnys_calendar("2020-01-01", "2020-06-30")
    for ts_str in ("2020-05-04T11:00:00Z", "2020-05-04T15:00:00Z", "2020-05-04T21:30:00Z", "2020-05-09T14:00:00Z"):
        k, _ = resolve_known_at_utc(ts_str, "2020-05-04")
        m = map_filing_availability(k, cal)
        assert k < m["decision_close_utc"] < m["execution_timestamp_utc"]


def test_quarterly_cash_flow_reconstruction():
    assert discrete_quarter_flow(100.0, fiscal_quarter=1, is_discrete=False) == 100.0
    assert discrete_quarter_flow(260.0, previous_ytd=100.0, fiscal_quarter=2, is_discrete=False) == 160.0
    assert discrete_quarter_flow(410.0, previous_ytd=260.0, fiscal_quarter=3, is_discrete=False) == 150.0
    assert np.isnan(discrete_quarter_flow(260.0, previous_ytd=None, fiscal_quarter=2, is_discrete=False))


def test_annual_minus_q3_reconstruction():
    assert discrete_quarter_flow(600.0, previous_ytd=410.0, fiscal_quarter=4, is_discrete=False) == 190.0
    facts = pd.DataFrame(
        [
            {"concept": "operating_cash_flow", "statement_type": "flow", "period_start": "2020-01-01", "period_end": "2020-09-30",
             "dur_kind": "YTD3", "val": 410.0, "known_at": pd.Timestamp("2020-11-01T21:00:00Z"), "accession_number": "A3", "tag_priority": 1},
            {"concept": "operating_cash_flow", "statement_type": "flow", "period_start": "2020-01-01", "period_end": "2020-12-31",
             "dur_kind": "FY", "val": 600.0, "known_at": pd.Timestamp("2021-02-15T21:00:00Z"), "accession_number": "A4", "tag_priority": 1},
        ]
    )
    q_rows, _ = _reconstruct_single_issuer_vintage(
        facts, "CIK1", "AAA", "Tech", "A4",
        pd.Timestamp("2021-02-15T21:00:00Z"),
        pd.Timestamp("2021-02-16"),
        pd.Timestamp("2021-02-17"),
        pd.Timestamp("2021-02-17T14:30:00Z"),
    )
    q4 = [r for r in q_rows if r["period_end"] == "2020-12-31"][0]
    assert q4["operating_cash_flow"] == pytest.approx(190.0)
    assert q4["operating_cash_flow_method"] == "fy_minus_ytd3"


def test_balance_sheet_not_differenced():
    facts = pd.DataFrame(
        [
            {"concept": "total_assets", "statement_type": "balance", "period_start": "2020-03-31", "period_end": "2020-03-31",
             "dur_kind": "INSTANT", "val": 1000.0, "known_at": pd.Timestamp("2020-05-01T21:00:00Z"), "accession_number": "A1", "tag_priority": 1},
            {"concept": "total_assets", "statement_type": "balance", "period_start": "2020-06-30", "period_end": "2020-06-30",
             "dur_kind": "INSTANT", "val": 1050.0, "known_at": pd.Timestamp("2020-08-01T21:00:00Z"), "accession_number": "A2", "tag_priority": 1},
        ]
    )
    q_rows, _ = _reconstruct_single_issuer_vintage(
        facts, "CIK1", "AAA", "Tech", "A2",
        pd.Timestamp("2020-08-01T21:00:00Z"),
        pd.Timestamp("2020-08-03"),
        pd.Timestamp("2020-08-04"),
        pd.Timestamp("2020-08-04T13:30:00Z"),
    )
    assert [r["total_assets"] for r in q_rows] == [1000.0, 1050.0]


def test_fiscal_year_transition():
    gap_df = pd.DataFrame({"fiscal_year": [2020, 2020, 2021, 2021], "fiscal_quarter": [1, 2, 1, 2], "val": [10.0, 10.0, 10.0, 10.0]})
    assert np.isnan(trailing_four_quarters(gap_df, "val"))
    ok_df = pd.DataFrame({"fiscal_year": [2020, 2020, 2020, 2021], "fiscal_quarter": [2, 3, 4, 1], "val": [10.0, 20.0, 30.0, 40.0]})
    assert trailing_four_quarters(ok_df, "val") == pytest.approx(100.0)


def test_incompatible_units_rejected():
    assert validate_unit("USD", "USD") is True
    assert validate_unit("EUR", "USD") is False
    assert validate_unit("shares", "USD") is False


def test_missing_inventory_not_zero():
    assert working_capital_features(100.0, 90.0, np.nan, 50.0, 500.0, 450.0) is None
    assert working_capital_features(100.0, 90.0, 60.0, np.nan, 500.0, 450.0) is None


def test_missing_financial_data_not_imputed():
    assert np.isnan(earnings_quality(100.0, np.nan, 1000.0, 900.0))
    assert acceleration_features(100.0, 95.0, 90.0, 85.0, np.nan, 10.0) is None
    assert np.isnan(safe_ratio(10.0, 0.0))


def test_industry_neutral_ranking():
    df = pd.DataFrame(
        {
            "industry": ["A"] * 10 + ["B"] * 10,
            "val": list(range(1, 11)) + list(range(101, 111)),
        }
    )
    z = industry_standardize(df, "val", minimum_peers=10)
    pct = industry_percentile(df, "val", minimum_peers=10)
    assert z.iloc[:10].mean() == pytest.approx(0.0, abs=1e-9)
    assert z.iloc[10:].mean() == pytest.approx(0.0, abs=1e-9)
    assert pct.iloc[9] == pytest.approx(1.0)
    assert pct.iloc[19] == pytest.approx(1.0)


def test_minimum_peer_count():
    df = pd.DataFrame({"industry": ["Small"] * 9 + ["Ok"] * 10, "val": np.arange(19, dtype=float)})
    z = industry_standardize(df, "val", minimum_peers=10)
    p = industry_percentile(df, "val", minimum_peers=10)
    assert z.iloc[:9].isna().all()
    assert p.iloc[:9].isna().all()
    assert z.iloc[9:].notna().all()


def test_historical_membership_causality():
    sm = pd.DataFrame(
        [
            {"issuer_id": "CIK1", "membership_effective_from": "2018-01-01T00:00:00Z", "membership_effective_to": pd.NaT,
             "membership_known_at": "2018-01-01T00:00:00Z"},
            {"issuer_id": "CIK2", "membership_effective_from": "2015-01-01T00:00:00Z", "membership_effective_to": "2019-06-01T00:00:00Z",
             "membership_known_at": "2015-01-01T00:00:00Z"},
        ]
    )
    assert members_at(sm, "2017-01-01T00:00:00Z") == {"CIK2"}
    assert members_at(sm, "2018-06-01T00:00:00Z") == {"CIK1", "CIK2"}
    assert members_at(sm, "2020-01-01T00:00:00Z") == {"CIK1"}


def test_delisting_handling():
    assert np.isnan(apply_delisting_proceeds(100.0, 50.0, np.nan))
    assert apply_delisting_proceeds(100.0, 50.0, 120.0) == pytest.approx(0.20)


def test_issuer_identifier_mapping():
    sm = pd.DataFrame(
        [
            {"issuer_id": "CIK0000320193", "ticker": "AAPL",
             "ticker_valid_from": "2016-01-04T00:00:00Z", "ticker_valid_to": pd.NaT},
        ]
    )
    assert map_issuer_identifier(sm, "AAPL", "2020-01-01") == "CIK0000320193"
    assert map_issuer_identifier(sm, "AAPL", "2015-01-01") is None


def test_no_future_price_leakage():
    cal = pd.bdate_range("2020-01-02", periods=10)
    opens = pd.DataFrame({"AAA": np.linspace(10.0, 19.0, 10), "TLT": 100.0}, index=cal)
    eq = pd.DataFrame({"AAA": [0.1] * 10}, index=cal)
    et = pd.DataFrame({"TLT": [0.2] * 10}, index=cal)
    al = pd.DataFrame({"equity": 1.0, "defensive": 1.0}, index=cal)
    b1 = simulate_physical_book(opens, eq, et, al, {"AAA": 15.0, "TLT": 5.0})
    opens2 = opens.copy()
    opens2.iloc[6:, 0] = 500.0
    b2 = simulate_physical_book(opens2, eq, et, al, {"AAA": 15.0, "TLT": 5.0})
    np.testing.assert_allclose(b1["daily"]["net_ret"].iloc[:5], b2["daily"]["net_ret"].iloc[:5])


def test_equity_position_constraints():
    cal = pd.bdate_range("2020-01-02", periods=40)
    base_eq = pd.DataFrame({"AAPL": 0.25, "MSFT": 0.25}, index=cal)
    base_et = pd.DataFrame({"TLT": 0.50}, index=cal)
    base_al = pd.DataFrame({"equity": 1.0, "defensive": 1.0}, index=cal)
    eq_agg, etf_agg, _, _ = combine_sleeve_targets(
        base_eq, base_et, base_al, 0.80,
        {"S10": pd.DataFrame({"AAPL": 0.50}, index=cal)},
        {"S10": 0.20},
        {"base": pd.Series(0.0, index=cal), "S10": pd.Series(0.0, index=cal)},
        cal, max_gross=1.0, max_pos=0.10, max_sector=0.30,
    )
    assert float(eq_agg.max().max()) <= 0.10 + 1e-12
    assert float((eq_agg.sum(axis=1) + etf_agg.sum(axis=1)).max()) <= 1.0 + 1e-12


def test_combined_physical_holdings():
    cal = pd.bdate_range("2020-01-02", periods=10)
    opens = pd.DataFrame({"AAPL": np.linspace(100, 109, 10), "TLT": np.linspace(50, 51, 10)}, index=cal)
    eq = pd.DataFrame({"AAPL": 0.10}, index=cal)
    et = pd.DataFrame({"TLT": 0.20}, index=cal)
    al = pd.DataFrame({"equity": 1.0, "defensive": 1.0}, index=cal)
    book = simulate_physical_book(opens, eq, et, al, {"AAPL": 15.0, "TLT": 5.0})
    recon = reconcile_v10_book(book, ["AAPL"], ["TLT"], opens)
    assert recon["reconciled"] is True


def test_overlapping_event_attribution():
    cal = pd.bdate_range("2020-01-02", periods=10)
    eq = pd.DataFrame({"AAPL": [0.05] * 10}, index=cal)
    p1 = [LotPlan("T1", "S1", "AAPL", "Technology", 1, 5, 0.05)]
    p2 = {"S10": [LotPlan("T2", "S10", "AAPL", "Technology", 3, 7, 0.05)]}
    df = count_funded_equity_events(eq, p1, p2, cal)
    assert len(df) == 2
    assert set(df["sleeve"]) == {"S1", "S10"}


def test_no_double_execution_costs():
    cal = pd.bdate_range("2020-01-02", periods=5)
    opens = pd.DataFrame({"AAPL": 100.0, "TLT": 100.0}, index=cal)
    eq = pd.DataFrame({"AAPL": 0.10}, index=cal)
    et = pd.DataFrame({"TLT": 0.0}, index=cal)
    al = pd.DataFrame({"equity": 1.0, "defensive": 1.0}, index=cal)
    book = simulate_physical_book(opens, eq, et, al, {"AAPL": 15.0, "TLT": 5.0})
    # Entry ($10k * 15bp = $15) + exit ($10k * 15bp = $15) ~ $30
    assert book["fees"] == pytest.approx(30.0, abs=0.1)


def test_no_unintended_leverage():
    cal = pd.bdate_range("2020-01-02", periods=30)
    eq = pd.DataFrame({f"S{i}": 0.09 for i in range(15)}, index=cal)
    et = pd.DataFrame({"TLT": 0.50}, index=cal)
    al = pd.DataFrame({"equity": 1.0, "defensive": 1.0}, index=cal)
    eq_a, et_a, _, _ = combine_sleeve_targets(
        eq, et, al, 0.80, {}, {"S10": 0.20}, {"base": pd.Series(0.0, index=cal)}, cal
    )
    assert float((eq_a.sum(axis=1) + et_a.sum(axis=1)).max()) <= 1.0 + 1e-12


def test_actual_funded_event_count():
    cal = pd.bdate_range("2020-01-02", periods=10)
    eq = pd.DataFrame({"AAPL": [0.0] * 10}, index=cal)
    p1 = [LotPlan("T1", "S1", "AAPL", "Technology", 1, 5, 0.05)]
    df = count_funded_equity_events(eq, p1, {}, cal)
    assert df.empty
    freq = funded_equity_frequency(df, cal)
    assert freq["funded_entries"] == 0


def test_same_risk_free_benchmark():
    cal = pd.bdate_range("2020-01-02", periods=10)
    rates = pd.Series(0.04, index=cal)
    rf = cash_and_benchmark_returns(rates, cal)["risk_free_return"]
    r1 = pd.Series(0.001, index=cal)
    r2 = pd.Series(0.002, index=cal)
    c1 = comparable_sharpe(r1, rf)
    c2 = comparable_sharpe(r2, rf)
    assert np.isfinite(c1["annualized_excess_mean"]) and c2["annualized_excess_mean"] > c1["annualized_excess_mean"]


def test_cash_interest_reconciliation():
    cal = pd.bdate_range("2020-01-02", periods=6)
    rates = pd.Series(0.03, index=cal)
    opens = pd.DataFrame({"AAPL": 100.0, "TLT": 100.0}, index=cal)
    eq = pd.DataFrame({"AAPL": 0.0}, index=cal)
    et = pd.DataFrame({"TLT": 0.0}, index=cal)
    al = pd.DataFrame({"equity": 1.0, "defensive": 1.0}, index=cal)
    book = simulate_physical_book(opens, eq, et, al, {"AAPL": 15.0, "TLT": 5.0}, cash_rate=rates, haircut=0.005)
    expected_day0 = cash_interest_amount(100_000.0, 0.03, cal[0], cal[1], annual_haircut=0.005)
    assert book["daily"]["interest"].iloc[0] == pytest.approx(expected_day0)


def test_independent_stress_paths():
    cal = pd.bdate_range("2020-01-02", periods=10)
    opens = pd.DataFrame({"AAPL": np.linspace(100, 109, 10), "TLT": 100.0}, index=cal)
    eq = pd.DataFrame({"AAPL": 0.10}, index=cal)
    et = pd.DataFrame({"TLT": 0.0}, index=cal)
    al = pd.DataFrame({"equity": 1.0, "defensive": 1.0}, index=cal)
    b1 = simulate_physical_book(opens, eq, et, al, {"AAPL": 15.0, "TLT": 5.0})
    b15 = simulate_physical_book(opens, eq, et, al, {"AAPL": 22.5, "TLT": 7.5})
    assert b15["fees"] > b1["fees"]


def test_paired_bootstrap_reproducibility():
    cal = pd.bdate_range("2020-01-02", periods=120)
    rng = np.random.default_rng(1)
    a = pd.Series(rng.normal(0.0005, 0.01, len(cal)), index=cal)
    b = pd.Series(rng.normal(0.0003, 0.01, len(cal)), index=cal)
    rf = pd.Series(0.0001, index=cal)
    r1 = paired_bootstrap_suite(a, b, rf, blocks=(20,), draws=200, seed=42)
    r2 = paired_bootstrap_suite(a, b, rf, blocks=(20,), draws=200, seed=42)
    assert r1 == r2


def test_protected_files_untouched():
    from src.event_alpha_v71.data import CACHE_HASHES, sha256

    for p, expected in CACHE_HASHES.items():
        assert sha256(p) == expected, f"Protected cache modified: {p}"
    assert (ROOT / "reports" / "event_v9" / "DECISION.md").is_file()
    assert (ROOT / "reports" / "event_v9" / "STRATEGY_COMPARISON.csv").is_file()


def test_dashboard_generation(tmp_path: Path):
    cal = pd.bdate_range("2020-01-02", periods=30)
    pd.DataFrame(
        [
            {
                "book": "V10_0", "data_quality": "SURVIVOR_UNIVERSE", "funded_equity_events": 10,
                "entries_per_week": 1.6, "net_sharpe": 1.2, "excess_sharpe": 0.9, "session_cagr": 0.08,
                "max_drawdown": -0.05, "stress_1_5x_sr": 1.1, "stress_2_0x_sr": 1.0,
                "avg_equity_exposure": 0.2, "avg_etf_exposure": 0.5, "avg_physical_cash": 0.3,
                "gate_verdict": "FAIL", "strict_pass": False,
            }
        ]
    ).to_csv(tmp_path / "comparison.csv", index=False)
    pd.DataFrame({"V10_0": np.linspace(0.0002, 0.0005, len(cal))}, index=cal).to_parquet(tmp_path / "daily_returns.parquet")
    out = build_dashboard(tmp_path, tmp_path / "dash.html")
    assert out.is_file() and out.stat().st_size > 1000


def test_report_consistency():
    cfg = V10Config()
    # Validate V10 frozen protocol exists when present and contains exact V10_0..V10_13
    p = cfg.report_dir / "FROZEN_PROTOCOL.md"
    if not p.is_file():
        pytest.skip("FROZEN_PROTOCOL.md not yet generated")
    txt = p.read_text(encoding="utf-8")
    for k in [f"V10_{i}" for i in range(14)]:
        assert k in txt
    assert "MSU WRDS" in txt
