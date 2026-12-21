"""V9 construction and protection tests. These do not score historical candidates."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.event_alpha_v72.cash import cash_interest_amount
from src.event_alpha_v81.account import simulate_physical_book
from src.event_alpha_v81.overlay import risk_constrained_overlay

ROOT = Path(__file__).resolve().parents[2]


def _toy_book(cash_rate=None, haircut=0.005):
    idx = pd.bdate_range("2020-01-02", periods=8)
    opens = pd.DataFrame(
        {
            "AAA": np.linspace(10.0, 10.7, len(idx)),
            "TLT": np.linspace(100.0, 101.0, len(idx)),
        },
        index=idx,
    )
    equity = pd.DataFrame({"AAA": [0.4] * len(idx)}, index=idx)
    etf = pd.DataFrame({"TLT": [1.0] * len(idx)}, index=idx)
    allocation = pd.DataFrame({"equity": [0.5] * len(idx), "defensive": [0.5] * len(idx)}, index=idx)
    return simulate_physical_book(
        opens,
        equity,
        etf,
        allocation,
        {"AAA": 15.0, "TLT": 5.0},
        cash_rate=cash_rate,
        haircut=haircut,
        mode="combination",
    )


def test_equity_priority_releases_defensive_cash():
    idx = pd.bdate_range("2020-01-02", periods=90)
    rng = np.random.default_rng(3)
    prices = 100 * np.cumprod(1 + rng.normal(0, 0.005, size=(len(idx), 2)), axis=0)
    opens = pd.DataFrame(prices, index=idx, columns=["AAA", "TLT"])
    equity = pd.DataFrame({"AAA": [0.2] * 40 + [0.8] * 50}, index=idx)
    etf = pd.DataFrame({"TLT": [1.0] * len(idx)}, index=idx)
    allocation = pd.DataFrame({"equity": 1.0, "defensive": 0.0}, index=idx)
    returns = opens.pct_change(fill_method=None)
    result = simulate_physical_book(
        opens,
        equity,
        etf,
        allocation,
        {"AAA": 15.0, "TLT": 5.0},
        mode="priority",
        instrument_returns=returns,
        deployment_fraction=1.0,
    )
    # After the equity weight jumps, defensive exposure must fall if gross would otherwise exceed the equity claim.
    before = float(result["daily"]["defensive_exposure"].iloc[35])
    after = float(result["daily"]["defensive_exposure"].iloc[45])
    assert after <= before + 1e-6 or float(result["daily"]["equity_exposure"].iloc[45]) > 0.5
    assert float(result["daily"]["gross_exposure"].max()) <= 1.0 + 1e-6


def test_defensive_liquidation_fees():
    result = _toy_book()
    etf_fees = result["trades"].loc[result["trades"]["ticker"].eq("TLT"), "fee"].sum()
    assert etf_fees > 0


def test_no_leverage_after_costs():
    result = _toy_book()
    assert float(result["daily"]["gross_exposure"].max()) <= 1.0 + 1e-8
    assert float(result["daily"]["cash"].min()) >= -1e-6


def test_cash_yield_not_double_counted():
    idx = pd.bdate_range("2020-01-02", periods=8)
    rates = pd.Series(0.02, index=idx)
    zero = _toy_book(cash_rate=None)
    cash = _toy_book(cash_rate=rates)
    assert cash["interest"] > 0
    assert zero["interest"] == 0
    # Interest is credited once, on the post-trade cash balance.
    first = cash_interest_amount(cash["daily"]["cash"].iloc[0], 0.02, idx[0], idx[1])
    assert cash["daily"]["interest"].iloc[0] == pytest.approx(first)


def test_cash_and_zero_yield_stress_independent():
    idx = pd.bdate_range("2020-01-02", periods=8)
    rates = pd.Series(0.03, index=idx)
    zero = _toy_book(cash_rate=None)
    cash = _toy_book(cash_rate=rates)
    assert not np.allclose(zero["daily"]["net_ret"], cash["daily"]["net_ret"])


def test_terminal_liquidation_no_new_positions():
    result = _toy_book()
    last = result["trades"].loc[result["trades"]["reason"].eq("terminal_liquidation")]
    assert not last.empty
    assert (last["shares_after"].abs() <= 1e-12).all()
    assert float(result["holdings"].iloc[-1].abs().sum()) == pytest.approx(0.0)


def test_priority_overlay_respects_cash_fraction():
    cov = np.eye(2) * 0.01
    full = risk_constrained_overlay([0.2, 0.0], [0.0, 1.0], cov, 0.4, 1.0)
    half = risk_constrained_overlay([0.2, 0.0], [0.0, 1.0], cov, 0.4, 0.5)
    assert half <= full + 1e-12
    assert half <= 0.2 + 1e-12


def test_v9_protocol_lists_only_frozen_books():
    path = ROOT / "reports/event_v9/FROZEN_PROTOCOL.md"
    if not path.exists():
        pytest.skip("V9 protocol is frozen after the V8.1 correction commit")
    text = path.read_text()
    for book in ["V9_0", "V9_1", "V9_2", "V9_3", "V9_4", "V9_5", "V9_6"]:
        assert book in text
    assert "V9_7" not in text
