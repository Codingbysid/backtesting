"""Next-open costs are charged on the net weight change, including the final exit."""

import numpy as np
import pandas as pd
import pytest

from src.ccfa_v2.execution import evaluate_strategy


def _opens(n=6):
    idx = pd.bdate_range("2024-01-02", periods=n)
    levels = pd.DataFrame(
        {
            "FRO": np.linspace(20, 20 + n - 1, n),
            "STNG": np.linspace(50, 50 + n - 1, n),
            "USO": np.full(n, 70.0),
        },
        index=idx,
    )
    return levels


def test_one_day_fade_charges_round_trip_once():
    opens = _opens()
    weights = pd.DataFrame(0.0, index=opens.index, columns=["FRO", "STNG", "USO"])
    weights.iloc[0] = [0.5, 0.0, -0.5]
    path = evaluate_strategy(weights, opens)
    # Entry on the decision day. The flatten on the next day pays the other 15 bps.
    assert np.isclose(path["cost"].iloc[0], 0.0015)
    assert np.isclose(path["cost"].iloc[1], 0.0015)
    # Decision day 0 earns open[2] / open[1] - 1. FRO is 22/21 - 1. USO is flat.
    gross = 0.5 * (22.0 / 21.0 - 1.0)
    assert np.isclose(path["gross_return"].iloc[0], gross)
    assert np.isclose(path["net_return"].iloc[0], gross - 0.0015)


def test_unchanged_weight_has_no_extra_cost_until_liquidation():
    opens = _opens(8)
    weights = pd.DataFrame([[0.5, 0.0, -0.5]] * len(opens), index=opens.index, columns=["FRO", "STNG", "USO"])
    path = evaluate_strategy(weights, opens)
    # First settled day pays entry. Middle days pay nothing. Last settled day pays the exit.
    assert np.isclose(path["cost"].iloc[0], 0.0015)
    assert np.isclose(path["cost"].iloc[1:-1], 0.0).all()
    assert np.isclose(path["cost"].iloc[-1], 0.0015)


def test_rejects_gross_above_one():
    opens = _opens()
    weights = pd.DataFrame(0.0, index=opens.index, columns=["FRO", "STNG", "USO"])
    weights.iloc[0] = [0.5, 0.5, -0.5]
    with pytest.raises(ValueError, match="Gross exposure"):
        evaluate_strategy(weights, opens)
