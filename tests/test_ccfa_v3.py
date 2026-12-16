"""Regression, causality, netting, drift-reconciliation, and isolation tests for CCFA V2.2 & V3."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.ccfa_v3.engine import reconcile_fixed_share_drift, simulate_v3
from src.ccfa_v3.metrics import (
    build_v3_trade_ledger,
    count_funded_economic_openings,
    weekly_distribution,
)
from src.ccfa_v3.strategies import build_v3_portfolio_combinations, build_v3_sleeves
from src.ccfa_v3.v22_nested import build_nested_rv_and_mixes, build_pair_books, nested_select_pair

REPO_ROOT = Path(__file__).resolve().parents[1]
PROTECTED_PATHS = {
    "scripts/paper_trade_us_gulf.py",
    "src/ccfa_strategy.py",
    "run_ccfa.py",
    "main.py",
    "src/config.py",
    "src/strategy.py",
    "reports/paper_status.md",
}
PROTECTED_PREFIXES = (
    "src/backtest/",
    "infra/",
    "data/",
    "outputs/ccfa_v2/",
    "reports/ccfa_v2/",
    "reports/ccfa_v2_1/",
)


def _toy_panel(n: int = 340, seed: int = 23):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2023-06-01", periods=n)
    tickers = [
        "FRO", "STNG", "DHT", "TNK", "INSW", "ASC", "TRMD",
        "USO", "SPY", "XLE", "XLF", "XLK", "XLV",
        "AAPL", "MSFT", "XOM", "JPM", "UNH",
    ]
    etfs = {"USO", "SPY", "XLE", "XLF", "XLK", "XLV"}
    op_data, cl_data, bps_data, brw_data, el_data, kind_data = {}, {}, {}, {}, {}, {}
    for t in tickers:
        ret = rng.normal(0.0002, 0.015, n)
        op = 50.0 * np.exp(np.cumsum(ret))
        cl = op * np.exp(rng.normal(0.0, 0.005, n))
        op_data[t] = op
        cl_data[t] = cl
        bps_data[t] = np.full(n, 5.0 if t in etfs else 15.0)
        brw_data[t] = np.full(n, 50.0 if t in etfs else 200.0)
        el_data[t] = np.ones(n, dtype=int)
        kind_data[t] = ["etf" if t in etfs else "stock"] * n

    opens = pd.DataFrame(op_data, index=idx)
    closes = pd.DataFrame(cl_data, index=idx)
    cost = pd.DataFrame(bps_data, index=idx)
    borrow = pd.DataFrame(brw_data, index=idx)
    elig = pd.DataFrame(el_data, index=idx)
    kind = pd.DataFrame(kind_data, index=idx)
    scores = pd.DataFrame(
        {
            "news_z": rng.normal(0.0, 1.4, n),
            "buoy_phys_z": rng.normal(0.0, 1.0, n),
            "buoy_staleness_days": np.zeros(n),
            "news_ok": np.ones(n, dtype=bool),
        },
        index=idx,
    )
    return opens, closes, cost, borrow, elig, kind, scores


def test_cost_reconciliation_weekend_borrow_and_terminal_exit():
    # Friday 2024-01-05 -> Monday 2024-01-08 is 3 calendar days (weekend carry)
    idx = pd.bdate_range("2024-01-05", periods=6)
    opens = pd.DataFrame({"FRO": 100.0, "USO": 100.0}, index=idx)
    cost = pd.DataFrame({"FRO": 25.0, "USO": 5.0}, index=idx)
    borrow = pd.DataFrame({"FRO": 200.0, "USO": 365.0}, index=idx)  # 365 bps/yr = 1 bp/day on USO short
    w = pd.DataFrame(0.0, index=idx, columns=["FRO", "USO"])
    w.iloc[0] = [0.50, -0.50]  # Held on Monday (pos 1) -> exited Tuesday (pos 2)
    path = simulate_v3(w, opens, cost, borrow)
    ledger = build_v3_trade_ledger("test", w, path)

    # Monday->Tuesday is 1 calendar day carry = 0.5 * 365 / 365 / 1e4 = 0.00005
    expected_fees = 2.0 * (0.50 * 25.0 + 0.50 * 5.0) / 1e4  # 0.0030
    expected_carry = 0.50 * (365.0 / 365.0 / 1e4) * 1.0
    assert np.isclose(path["fees"].sum(), expected_fees)
    assert np.isclose(path["carry"].sum(), expected_carry)
    assert np.isclose(ledger.loc[0, "fees"], expected_fees)
    assert np.isclose(ledger.loc[0, "borrow_cost"], expected_carry)
    expected_compounded_net = (1.0 - (0.0015 + expected_carry)) * (1.0 - 0.0015) - 1.0
    assert np.isclose(ledger.loc[0, "net_pnl"], expected_compounded_net, atol=1e-9)

    # Hold across weekend (decision Thursday -> held Friday -> exit Monday): 3 calendar days weekend carry
    w_wknd = pd.DataFrame(0.0, index=idx, columns=["FRO", "USO"])
    # idx[0]=Fri, idx[1]=Mon, idx[2]=Tue, idx[3]=Wed, idx[4]=Thu, idx[5]=Fri
    # Hold from Mon (w at idx[0]) through Fri (idx[5] is terminal; use w at idx[0..4] to hold across idx[1..4])
    idx2 = pd.bdate_range("2024-01-04", periods=6)  # Thu, Fri, Mon, Tue, Wed, Thu
    opens2 = pd.DataFrame({"FRO": 100.0, "USO": 100.0}, index=idx2)
    cost2 = pd.DataFrame({"FRO": 0.0, "USO": 0.0}, index=idx2)
    borrow2 = pd.DataFrame({"FRO": 0.0, "USO": 365.0}, index=idx2)
    w2 = pd.DataFrame(0.0, index=idx2, columns=["FRO", "USO"])
    w2.iloc[0] = [0.50, -0.50]  # held on Fri (idx2[1]), Fri->Mon = 3 calendar days
    p2 = simulate_v3(w2, opens2, cost2, borrow2)
    assert np.isclose(p2["carry"].iloc[0], 0.50 * (365.0 / 365.0 / 1e4) * 3.0)


def test_fixed_share_drift_reconciliation():
    idx = pd.bdate_range("2024-01-02", periods=10)
    opens = pd.DataFrame(
        {"FRO": [10, 10, 12, 14, 13, 15, 16, 16, 16, 16], "USO": [10, 10, 10, 9, 10, 10, 10, 10, 10, 10]},
        index=idx,
        dtype=float,
    )
    cost = pd.DataFrame({"FRO": 25.0, "USO": 5.0}, index=idx)
    borrow = pd.DataFrame({"FRO": 200.0, "USO": 50.0}, index=idx)
    w = pd.DataFrame(0.0, index=idx, columns=["FRO", "USO"])
    w.iloc[1:6] = [0.50, -0.50]  # Constant target weights while prices move
    rec = reconcile_fixed_share_drift(w, opens, cost, borrow)
    # Fixed-share drift avoids daily rebalancing fees compared to literal daily target-weight rebalancing
    assert rec["drift_annual_turnover"] < rec["true_rebal_annual_turnover"]
    assert rec["drift_annual_cost_bps"] < rec["true_rebal_annual_cost_bps"]


def test_stale_scores_missing_news_and_missing_opens():
    opens, _, cost, borrow, _, _, scores = _toy_panel(60)
    from src.ccfa_v2_1.challengers import CHALLENGER_SPECS, run_challenger

    stale_scores = scores.copy()
    stale_scores["news_z"] = 5.0
    stale_scores["buoy_phys_z"] = 5.0
    stale_scores["buoy_staleness_days"] = 4  # Stale > 3 days
    w_stale, _ = run_challenger(stale_scores, CHALLENGER_SPECS[0])
    assert (w_stale == 0.0).all().all()

    null_news = scores.copy()
    null_news["news_z"] = np.nan
    null_news["news_ok"] = False
    w_null, _ = run_challenger(null_news, CHALLENGER_SPECS[0])
    assert (w_null == 0.0).all().all()

    bad_opens = opens[["FRO", "USO"]].copy()
    bad_opens.iloc[2, 0] = np.nan
    w_act = pd.DataFrame(0.0, index=bad_opens.index, columns=["FRO", "USO"])
    w_act.iloc[0] = [0.5, -0.5]
    with pytest.raises(ValueError, match="missing active open"):
        simulate_v3(w_act, bad_opens, cost[["FRO", "USO"]], borrow[["FRO", "USO"]])


def test_future_mutation_invariance_v22_and_v3():
    opens, closes, cost, borrow, elig, kind, scores = _toy_panel(340, seed=99)
    pairs = build_pair_books(closes, elig, closes.columns)

    # Mutate final 40 rows dramatically
    opens_m = opens.copy()
    closes_m = closes.copy()
    opens_m.iloc[-40:] *= 4.0
    closes_m.iloc[-40:] *= 4.0
    pairs_m = build_pair_books(closes_m, elig, closes_m.columns)

    # 1. Nested pair selection up to train_end = 280 must be bit-identical
    w1, s1 = nested_select_pair(pairs, opens, cost, borrow, elig, train_end=280)
    w2, s2 = nested_select_pair(pairs_m, opens_m, cost, borrow, elig, train_end=280)
    assert w1 == w2
    assert s1 == s2

    # 2. All V3 sleeves must be identical prior to the mutation boundary (except momentum/vol warmup is strictly causal)
    rv_base = pairs["FRO_INSW"]
    rv_mut = pairs_m["FRO_INSW"]
    sleeves_1, _, aux_1 = build_v3_sleeves(opens, closes, elig, kind, scores, rv_base)
    sleeves_2, _, aux_2 = build_v3_sleeves(opens_m, closes_m, elig, kind, scores, rv_mut)
    for name in sleeves_1:
        pd.testing.assert_frame_equal(sleeves_1[name].iloc[:-40], sleeves_2[name].iloc[:-40])

    # 3. Training-only inverse-vol mix (P7) & V3 nested admitted portfolios up to -40 must be identical
    mix1, log1 = build_nested_rv_and_mixes(aux_1["base"], aux_1["moderate"], aux_1["basket"], pairs, opens, cost, borrow, elig)
    mix2, log2 = build_nested_rv_and_mixes(aux_2["base"], aux_2["moderate"], aux_2["basket"], pairs_m, opens_m, cost, borrow, elig)
    pd.testing.assert_frame_equal(mix1["P7_invvol_prod_rv"].iloc[:-40], mix2["P7_invvol_prod_rv"].iloc[:-40])

    p1, _, _ = build_v3_portfolio_combinations(sleeves_1, opens, cost, borrow)
    p2, _, _ = build_v3_portfolio_combinations(sleeves_2, opens_m, cost, borrow)
    pd.testing.assert_frame_equal(p1["V3_nested_admitted"].iloc[:-40], p2["V3_nested_admitted"].iloc[:-40])
    pd.testing.assert_frame_equal(p1["V3_invvol_admitted"].iloc[:-40], p2["V3_invvol_admitted"].iloc[:-40])


def test_event_grouping_offset_netting_and_same_day_reruns():
    idx = pd.bdate_range("2024-01-02", periods=10)
    cols = ["FRO", "STNG", "DHT", "USO"]
    s1 = pd.DataFrame(0.0, index=idx, columns=cols)
    s2 = pd.DataFrame(0.0, index=idx, columns=cols)

    # Day 1: s1 opens a 4-ticker basket (must count as ONE funded opening, not 4 legs!)
    s1.iloc[1:4] = [0.25, 0.25, 0.25, -0.25]
    # Day 5: s1 opens long FRO/short USO while s2 opens exact opposite -> cancels to 0!
    s1.iloc[5:7] = [0.50, 0.0, 0.0, -0.50]
    s2.iloc[5:7] = [-0.50, 0.0, 0.0, 0.50]

    port = 0.5 * s1 + 0.5 * s2
    funded = count_funded_economic_openings(port, {"s1": s1, "s2": s2}, {"s1": 0.5, "s2": 0.5})
    assert int(funded.sum()) == 1  # Only Day 1 basket opening survives netting; Day 5 canceled!

    dist = weekly_distribution(funded)
    assert dist["zero_week_share"] >= 0.0

    # Same-day reruns are idempotent
    opens, closes, cost, borrow, elig, kind, scores = _toy_panel(340, seed=11)
    pairs = build_pair_books(closes, elig, closes.columns)
    sl_a, _, _ = build_v3_sleeves(opens, closes, elig, kind, scores, pairs["FRO_INSW"])
    sl_b, _, _ = build_v3_sleeves(opens, closes, elig, kind, scores, pairs["FRO_INSW"])
    for k in sl_a:
        pd.testing.assert_frame_equal(sl_a[k], sl_b[k])


def test_production_files_untouched():
    # Check V1/V2 production paths vs edf6457, and V2.1 reports vs ancestor 6f5bbc7
    proc_prod = subprocess.run(
        ["git", "diff", "--name-only", "edf6457"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    v1_protected_prefixes = ("src/backtest/", "infra/", "data/", "outputs/ccfa_v2/", "reports/ccfa_v2/")
    for p in [ln.strip() for ln in proc_prod.stdout.splitlines() if ln.strip()]:
        assert p not in PROTECTED_PATHS, f"Protected production file modified: {p}"
        for pref in v1_protected_prefixes:
            assert not p.startswith(pref), f"Protected prefix modified: {p}"

    proc_v21 = subprocess.run(
        ["git", "diff", "--name-only", "6f5bbc7"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    for p in [ln.strip() for ln in proc_v21.stdout.splitlines() if ln.strip()]:
        assert not p.startswith("reports/ccfa_v2_1/"), f"V2.1 report modified in V3 branch: {p}"
