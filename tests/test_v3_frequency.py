from pathlib import Path

import pandas as pd
import pytest

from src.ccfa_v3.frequency import audit, decision, verdict
from src.ccfa_v3.metrics import count_funded_economic_openings
from src.ccfa_v3.strategies import sector_forecast
from tests.test_ccfa_v3 import _toy_panel


@pytest.mark.parametrize("rate,passes", [(1.99, False), (2, True), (3, True), (3.01, False)])
def test_frequency_band(rate, passes):
    assert (verdict(True, rate) == "SHADOW_TEST_TARGET_MET") == passes
    assert verdict(False, rate) == "REJECT"


def test_replay_saved_episodes(tmp_path):
    folder = Path(__file__).parents[1] / "reports" / "ccfa_v3"
    for name in ["SELECTION_LOG", "WEEKLY_COUNTS", "STRATEGY_COMPARISON", "TRADE_LEDGER"]:
        file = folder / (name + ".csv")
        (tmp_path / file.name).write_bytes(file.read_bytes())
    weekly = audit(tmp_path)
    assert weekly.shape[1] == len(pd.read_csv(folder / "STRATEGY_COMPARISON.csv"))
    assert weekly.ge(0).all().all()


def test_secondary_does_not_substitute():
    row = dict(Strategy="example", Family="V3_sleeve", Net_Sharpe=2.,
               Genuine_Entries_Per_Week=.3, Independent_Events_Per_Week=2.5,
               Recommendation="SHADOW_LOW_FREQ", Pct_Zero_Trade_Weeks=.7,
               Pct_Weeks_2_3_Trades=0, Sharpe_1_5x_Costs=1., Maximum_Drawdown=-.1,
               Positive_Validation_Folds=1.)
    report = decision(pd.DataFrame([row]))
    assert "frequency and all performance gates — None" in report
    assert "funded sleeve openings per week — example" in report


def test_duplicates_and_reduction():
    w = pd.DataFrame({"a": [0., .5, .5, 0., 0.], "b": [0., -.5, -.5, 0., 0.]})
    assert count_funded_economic_openings(w, {"one": w, "two": w}).sum() == 1
    opposite = -.5 * w
    opposite.iloc[1] = 0.
    assert count_funded_economic_openings(w+opposite, {"a": w, "b": opposite}).sum() == 1


def test_sector_forecast_causal_and_cost_aware():
    op, cl, cost, borrow, eligible, _, _ = _toy_panel()
    w = sector_forecast(op, cl, eligible, cost, borrow)
    assert w.abs().sum(axis=1).max() == 1.
    assert w.sum(axis=1).eq(0).all()
    assert w.abs().max().max() <= .25
    assert not sector_forecast(op, cl, eligible, cost * 1000, borrow).any().any()
    op.iloc[231:] *= 100
    cl.iloc[231:] /= 100
    changed = sector_forecast(op, cl, eligible, cost, borrow)
    pd.testing.assert_frame_equal(w.iloc[:231], changed.iloc[:231])
