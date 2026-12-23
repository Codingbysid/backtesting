"""Focused tests for V10.1 corrected matched random controls."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha_v101.controls import (
    eligible_control_pool,
    evaluate_selected_controls,
    leave_one_issuer_out,
    prepare_control_draws,
)


def _toy_panel():
    cal = pd.bdate_range("2020-01-02", periods=60)
    cols = ["AAA", "AAAB", "BBB", "CCC", "DDD", "EEE"]
    elig = pd.DataFrame(True, index=cal, columns=cols)
    closes = pd.DataFrame(100.0, index=cal, columns=cols)
    volumes = pd.DataFrame({c: 1_000_000.0 + i * 100_000.0 for i, c in enumerate(cols)}, index=cal)
    opens = pd.DataFrame({c: np.linspace(100.0, 110.0, len(cal)) for c in cols}, index=cal)
    smap = {c: "Tech" for c in cols}
    imap = {"AAA": "CIK1", "AAAB": "CIK1", "BBB": "CIK2", "CCC": "CIK3", "DDD": "CIK4", "EEE": "CIK5"}
    ev = pd.DataFrame([{"execution_date": cal[25], "ticker": "AAA"}])
    return cal, elig, opens, closes, volumes, smap, imap, ev


def test_control_excludes_original_issuer():
    _, elig, _, closes, volumes, smap, _, _ = _toy_panel()
    adv = (closes * volumes).shift(1).rolling(20, min_periods=10).mean()
    pool = eligible_control_pool(elig.iloc[25], adv.iloc[25], smap, "AAA")
    assert "AAA" not in pool


def test_control_excludes_other_share_classes():
    _, elig, _, closes, volumes, smap, imap, _ = _toy_panel()
    adv = (closes * volumes).shift(1).rolling(20, min_periods=10).mean()
    pool = eligible_control_pool(elig.iloc[25], adv.iloc[25], smap, "AAA", issuer_map=imap)
    assert "AAA" not in pool and "AAAB" not in pool


def test_future_prices_do_not_change_control_selection():
    cal, elig, opens, closes, volumes, smap, imap, ev = _toy_panel()
    r1, d1 = prepare_control_draws(ev, elig, closes, volumes, smap, imap, draws=50, seed=42)
    closes2 = closes.copy()
    closes2.iloc[26:] = np.nan
    r2, d2 = prepare_control_draws(ev, elig, closes2, volumes, smap, imap, draws=50, seed=42)
    assert r1.equals(r2)
    assert (d1[0] == d2[0]).all()


def test_missing_future_return_does_not_redraw():
    cal, elig, opens, closes, volumes, smap, imap, ev = _toy_panel()
    rec, draws = prepare_control_draws(ev, elig, closes, volumes, smap, imap, draws=50, seed=42)
    opens_miss = opens.copy()
    opens_miss.iloc[35, opens_miss.columns.get_loc(str(draws[0][0]))] = np.nan
    res = evaluate_selected_controls(rec, draws, opens_miss, horizon=10, cost_rt=0.003)
    assert res["missing_control_cells"] >= 1


def test_right_censored_events_reported():
    cal, elig, opens, closes, volumes, smap, imap, _ = _toy_panel()
    ev = pd.DataFrame([{"execution_date": cal[55], "ticker": "AAA"}])
    rec, draws = prepare_control_draws(ev, elig, closes, volumes, smap, imap, draws=20, seed=42)
    res = evaluate_selected_controls(rec, draws, opens, horizon=10, cost_rt=0.003)
    assert res["right_censored"] == 1 and res["status"] == "INSUFFICIENT_COVERAGE"


def test_no_match_reported():
    cal, elig, opens, closes, volumes, _, imap, ev = _toy_panel()
    solo_map = {"AAA": "UniqueSector"}
    rec, draws = prepare_control_draws(ev, elig, closes, volumes, solo_map, imap, draws=20, seed=42)
    assert rec.iloc[0]["status"] == "NO_MATCH"
    res = evaluate_selected_controls(rec, draws, opens, horizon=10)
    assert res["no_match"] == 1


def test_control_reproducible_seed():
    _, elig, _, closes, volumes, smap, imap, ev = _toy_panel()
    _, d1 = prepare_control_draws(ev, elig, closes, volumes, smap, imap, draws=50, seed=99)
    _, d2 = prepare_control_draws(ev, elig, closes, volumes, smap, imap, draws=50, seed=99)
    assert (d1[0] == d2[0]).all()


def test_control_eligibility_is_causal():
    cal, elig, _, closes, volumes, smap, imap, ev = _toy_panel()
    # Mutating day 25 close/volume must NOT affect lagged ADV on day 25
    closes2 = closes.copy()
    closes2.iloc[25:] = 99999.0
    r1, d1 = prepare_control_draws(ev, elig, closes, volumes, smap, imap, draws=30, seed=7)
    r2, d2 = prepare_control_draws(ev, elig, closes2, volumes, smap, imap, draws=30, seed=7)
    assert r1.equals(r2)
    assert (d1[0] == d2[0]).all()


def test_issuer_leave_one_out():
    df = pd.DataFrame(
        {
            "issuer": [f"I{i%5}" for i in range(50)],
            "score": np.arange(50, dtype=float),
            "ret": np.arange(50, dtype=float) * 0.01,
        }
    )
    loo = leave_one_issuer_out(df, "issuer", "score", "ret")
    assert len(loo) == 5
    assert (loo["rank_ic"] > 0.99).all()
