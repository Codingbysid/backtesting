from pathlib import Path

import pandas as pd
import pytest

from src.event_alpha.config import EventAlphaConfig
from src.event_alpha.frequency import compute_weekly_distribution, in_target
from src.event_alpha.portfolio import simulate_overlapping_events
from src.event_alpha.signals import EventCandidate


def test_partial_iso_year_and_empty_week():
    dates = pd.to_datetime(["2020-12-31", "2021-01-01", "2021-01-11"])
    w = compute_weekly_distribution(pd.DataFrame(), dates)
    assert w.week.tolist() == ["2020-W53", "2021-W01", "2021-W02"]
    assert w.total_entries.tolist() == [0, 0, 0]


@pytest.mark.parametrize("entries,ok", [(19999, False), (20000, True), (30000, True), (30001, False)])
def test_inclusive_without_rounding(entries, ok):
    assert in_target(entries, 10000) is ok


def test_portfolio_calendar_and_end_only_slice():
    dates = pd.to_datetime(["2020-12-31", "2021-01-04", "2021-01-05", "2021-01-18"])
    op = pd.DataFrame({"XOM": 100.}, index=dates)
    event = EventCandidate(sleeve="S2", ticker="XOM", sector="Energy", signal_date=dates[0],
                           hold_bars=1, score=1., reason="test")
    r = simulate_overlapping_events([event], op, EventAlphaConfig(), eval_end="2021-01-05")
    assert r["metrics"]["trades_per_week"] == .5
    assert compute_weekly_distribution(r["trades"], r["daily"].index).total_entries.tolist() == [0, 1]


def test_committed_ledger():
    root = Path(__file__).resolve().parents[2] / "reports/event_alpha"
    t = pd.read_csv(root / "TRADE_LEDGER.csv")
    w = pd.read_csv(root / "WEEKLY_DISTRIBUTION.csv")
    ids = pd.to_datetime(t.entry_date).dt.strftime("%G-W%V")
    counts = ids.value_counts().reindex(w.week, fill_value=0)
    assert counts.sum() == len(t)
    assert counts.tolist() == w.total_entries.tolist()
    comparison = pd.read_csv(root / "STRATEGY_COMPARISON.csv")
    assert (comparison.n_trades.div(len(w)).round(3) == comparison.trades_per_wk).all()
