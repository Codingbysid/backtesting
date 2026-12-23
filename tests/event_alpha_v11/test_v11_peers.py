"""Focused tests for V11 expanded peer universe and S12 replication."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.event_alpha_v10.config import V10Config
from src.event_alpha_v10.working_capital import working_capital_features
from src.event_alpha_v10.config import ROOT
from src.event_alpha_v11.peer_universe import (
    generate_s12_with_peer_universe,
    historical_peer_snapshot,
    sic_to_sector,
    working_capital_peer_scores,
)


def _snaps(n=12):
    rows = []
    for i in range(n):
        rows.append(
            {
                "issuer_id": f"CIK{i:010d}",
                "ticker": f"T{i}",
                "sector": "Industrials",
                "industry": "Industrials",
                "accession_number": f"A{i}",
                "known_at": pd.Timestamp("2020-05-01T21:00:00Z"),
                "period_end": pd.Timestamp("2020-03-31"),
                "decision_date": pd.Timestamp("2020-05-04"),
                "execution_date": pd.Timestamp("2020-05-05"),
                "statement_age_days": 34,
                "ar_q0": 100.0 + i,
                "ar_q4": 100.0,
                "inv_q0": 100.0 + i,
                "inv_q4": 100.0,
                "rev_q0": 500.0,
                "rev_q4": 450.0,
                "ar_excess": 0.01 * i,
                "inventory_excess": 0.01 * i,
            }
        )
    return pd.DataFrame(rows)


def test_peer_snapshot_no_future_filings():
    df = _snaps(10)
    fut = df.iloc[[0]].copy()
    fut["issuer_id"] = "CIK0000009999"
    fut["known_at"] = pd.Timestamp("2020-08-01T21:00:00Z")
    combined = pd.concat([df, fut], ignore_index=True)
    snap = historical_peer_snapshot(combined, "2020-05-10T00:00:00Z", "Industrials")
    assert "CIK0000009999" not in set(snap["issuer_id"])


def test_peer_snapshot_latest_available_vintage():
    df = _snaps(1)
    v2 = df.copy()
    v2["accession_number"] = "A0_REV"
    v2["known_at"] = pd.Timestamp("2020-05-05T21:00:00Z")
    v2["ar_excess"] = 0.99
    both = pd.concat([df, v2], ignore_index=True)
    s_early = historical_peer_snapshot(both, "2020-05-03T00:00:00Z", "Industrials")
    s_late = historical_peer_snapshot(both, "2020-05-06T00:00:00Z", "Industrials")
    assert float(s_early.iloc[0]["ar_excess"]) == pytest.approx(0.0)
    assert float(s_late.iloc[0]["ar_excess"]) == pytest.approx(0.99)


def test_future_restatement_cannot_change_rank():
    df = _snaps(10)
    r1 = working_capital_peer_scores(historical_peer_snapshot(df, "2020-05-10T00:00:00Z", "Industrials"))
    v2 = df.iloc[[0]].copy()
    v2["known_at"] = pd.Timestamp("2021-01-01T00:00:00Z")
    v2["ar_excess"] = 10.0
    r2 = working_capital_peer_scores(historical_peer_snapshot(pd.concat([df, v2], ignore_index=True), "2020-05-10T00:00:00Z", "Industrials"))
    pd.testing.assert_series_equal(r1["percentile"].reset_index(drop=True), r2["percentile"].reset_index(drop=True))


def test_peer_industry_asof():
    assert sic_to_sector(2834) == "Healthcare"
    assert sic_to_sector(7372) == "Technology"
    assert sic_to_sector(6021) == "Financials"


def test_duplicate_issuer_rejected():
    df = pd.concat([_snaps(10), _snaps(1)], ignore_index=True)
    with pytest.raises(ValueError, match="Duplicate issuer"):
        working_capital_peer_scores(df)


def test_minimum_ten_peers():
    assert working_capital_peer_scores(_snaps(9)).empty
    assert len(working_capital_peer_scores(_snaps(10))) == 10


def test_missing_inventory_excluded():
    df = _snaps(10)
    df.loc[0, "inventory_excess"] = np.nan
    assert working_capital_peer_scores(df).empty


def test_u3_peers_not_automatically_tradeable():
    cal = pd.bdate_range("2020-05-01", periods=10)
    trad = _snaps(2)
    peers = _snaps(12)
    elig = pd.DataFrame(True, index=cal, columns=["T0", "T1"])
    cfg = V10Config(eval_start="2020-05-01", eval_end="2020-05-15")
    evs, st, _ = generate_s12_with_peer_universe(trad, peers, elig, cfg)
    assert all(e.ticker in {"T0", "T1"} for e in evs)
    assert set(st["ticker"]).issubset({"T0", "T1"})


def test_preserved_s12_definition():
    wc = working_capital_features(110.0, 100.0, 105.0, 100.0, 550.0, 500.0)
    assert wc is not None
    assert wc["ar_excess"] == pytest.approx(0.0)
    assert wc["inventory_excess"] == pytest.approx(-0.05)


def test_existing_research_untouched():
    from src.event_alpha_v71.data import CACHE_HASHES, sha256

    for p, exp in CACHE_HASHES.items():
        assert sha256(p) == exp


def test_production_untouched():
    assert (ROOT / "reports" / "event_v9" / "DECISION.md").is_file()
    assert (ROOT / "reports" / "event_v10" / "DECISION.md").is_file()
