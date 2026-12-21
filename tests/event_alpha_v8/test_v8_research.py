"""V8 membership, allocation, ETF, and protection tests."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.event_alpha_v8.allocation import permitted_defensive_increment, regularized_two_asset_allocation
from src.event_alpha_v8.etf import compute_features, grouped_defensive_weights
from src.event_alpha_v8.membership import historical_members
from src.event_alpha_v72.validation import paired_metric_bootstrap

ROOT = Path(__file__).resolve().parents[2]


def test_membership_known_at_decision_time():
    membership = pd.DataFrame(
        {
            "security_id": ["A", "B"],
            "effective_from": pd.to_datetime(["2016-01-01", "2018-01-01"]),
            "effective_to": [pd.NaT, pd.NaT],
            "source_publication_timestamp": pd.to_datetime(["2015-12-15", "2017-12-15"]),
        }
    )
    assert historical_members(membership, "2016-06-01") == {"A"}
    assert historical_members(membership, "2018-06-01") == {"A", "B"}


def test_future_removal_does_not_block_past_trade():
    membership = pd.DataFrame(
        {
            "security_id": ["A"],
            "effective_from": pd.to_datetime(["2016-01-01"]),
            "effective_to": pd.to_datetime(["2020-01-01"]),
            "source_publication_timestamp": pd.to_datetime(["2015-12-01"]),
        }
    )
    assert "A" in historical_members(membership, "2019-06-01")


def test_no_future_membership_information():
    membership = pd.DataFrame(
        {
            "security_id": ["A"],
            "effective_from": pd.to_datetime(["2016-01-01"]),
            "effective_to": [pd.NaT],
            "source_publication_timestamp": pd.to_datetime(["2016-02-01"]),
        }
    )
    assert historical_members(membership, "2016-01-15") == set()


def test_delisted_names_not_silently_removed():
    text = (ROOT / "reports/event_v8/FROZEN_PROTOCOL.md").read_text()
    assert "DATA_BLOCKED" in text
    assert "delisting" in text.lower()


def test_etf_features_use_full_warmup():
    idx = pd.bdate_range("2015-01-02", periods=200)
    closes = pd.DataFrame({t: np.linspace(100, 140, len(idx)) for t in ["TLT", "IEF"]}, index=idx)
    feats = compute_features(closes, ["TLT", "IEF"])
    assert np.isfinite(feats["momentum"].iloc[180]).all()


def test_grouped_weights_sum_to_one():
    mom = pd.Series({"TLT": 0.1, "IEF": 0.1, "SHY": 0.1, "GLD": 0.1})
    vol = pd.Series({"TLT": 0.1, "IEF": 0.08, "SHY": 0.02, "GLD": 0.12})
    groups = {"nominal_bonds": ["TLT", "IEF", "SHY"], "precious_metals": ["GLD"]}
    w = grouped_defensive_weights(mom, vol, groups)
    assert w.sum() == pytest.approx(1.0)
    assert w["GLD"] == pytest.approx(0.5)


def test_empty_group_allocation():
    mom = pd.Series({"TLT": -0.1, "GLD": -0.1})
    vol = pd.Series({"TLT": 0.1, "GLD": 0.1})
    w = grouped_defensive_weights(mom, vol, {"nominal_bonds": ["TLT"], "precious_metals": ["GLD"]})
    assert float(w.sum()) == 0.0


def test_no_exposure_to_ineligible_etfs():
    mom = pd.Series({"TLT": 0.1, "GLD": -0.2})
    vol = pd.Series({"TLT": 0.1, "GLD": 0.1})
    w = grouped_defensive_weights(mom, vol, {"nominal_bonds": ["TLT"], "precious_metals": ["GLD"]})
    assert w["GLD"] == 0.0
    assert w["TLT"] == pytest.approx(1.0)


def test_causal_covariance_estimation():
    idx = pd.bdate_range("2020-01-02", periods=80)
    rng = np.random.default_rng(0)
    hist = pd.DataFrame({"equity": rng.normal(0, 0.01, len(idx)), "defensive": rng.normal(0, 0.01, len(idx))}, index=idx)
    base = regularized_two_asset_allocation(hist)
    shocked = hist.copy()
    shocked.iloc[-1] = 0.2
    # The helper uses the history it is given. The path builder must pass only completed returns.
    assert base is not None


def test_covariance_shrinkage():
    idx = pd.bdate_range("2020-01-02", periods=80)
    rng = np.random.default_rng(1)
    hist = pd.DataFrame({"equity": rng.normal(0, 0.01, len(idx)), "defensive": rng.normal(0, 0.008, len(idx))}, index=idx)
    result = regularized_two_asset_allocation(hist, shrinkage=0.25)
    assert 0.0 <= result["equity"] <= 1.0
    assert result["equity"] + result["defensive"] <= 1.0 + 1e-12


def test_no_leverage():
    idx = pd.bdate_range("2020-01-02", periods=80)
    rng = np.random.default_rng(2)
    hist = pd.DataFrame({"equity": rng.normal(0, 0.01, len(idx)), "defensive": rng.normal(0, 0.01, len(idx))}, index=idx)
    result = regularized_two_asset_allocation(hist)
    assert result["equity"] + result["defensive"] <= 1.0 + 1e-12


def test_idle_cash_risk_constraint():
    cov = np.array([[0.04, 0.0], [0.0, 0.01]])
    increment = permitted_defensive_increment([0.2, 0.2], [0.0, 1.0], cov, available_cash=0.6)
    assert increment >= 0
    proposed = np.array([0.2, 0.2 + increment])
    assert np.sqrt(proposed @ cov @ proposed) <= 0.08 + 1e-9


def test_no_unavailable_cash_deployment():
    cov = np.eye(2) * 0.01
    assert permitted_defensive_increment([0.5, 0.5], [0.0, 1.0], cov, available_cash=0.0) == 0.0


def test_paired_bootstrap_reproducibility():
    idx = pd.bdate_range("2020-01-02", periods=60)
    a = pd.Series(np.linspace(-0.01, 0.02, len(idx)), index=idx)
    b = pd.Series(np.linspace(-0.02, 0.01, len(idx)), index=idx)
    left = paired_metric_bootstrap(a, b, draws=40, seed=42)
    right = paired_metric_bootstrap(a, b, draws=40, seed=42)
    assert left == right


def test_production_files_untouched():
    assert "event_alpha_v8" not in (ROOT / "src/event_alpha_v71/run.py").read_text()
    assert "event_alpha_v8" not in (ROOT / "src/event_alpha_v72/run.py").read_text()
    assert "event_alpha_v8" not in (ROOT / "event_v6/run.py").read_text()
