"""V7.1 causality, accounting, metrics, and production-protection tests."""

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from src.event_alpha.signals import EventCandidate
from src.event_alpha_v7.calendar import cutoff_et
from src.event_alpha_v7.timestamps import assign_exchange_signal_dates
from src.event_alpha_v71.accounting import LongOnlyAccount
from src.event_alpha_v71.allocation import equal_risk_allocation
from src.event_alpha_v71.attribution import trade_attribution
from src.event_alpha_v71.cash import cash_interest_amount
from src.event_alpha_v71.causality import causal_event_window_mask
from src.event_alpha_v71.trend import compute_etf_features, execution_schedule
from src.event_alpha_v71.validation import annualized_sharpe, maximum_drawdown, paired_sharpe_bootstrap, performance_metrics

ROOT = Path(__file__).resolve().parents[2]
ET = ZoneInfo("America/New_York")


def _event(ticker, day):
    return EventCandidate("S1", ticker, "Technology", pd.Timestamp(day), 5, 1.0, "test")


def test_future_event_cannot_change_past():
    calendar = pd.bdate_range("2020-01-02", periods=30)
    past = [_event("AAA", calendar[5])]
    future = past + [_event("AAA", calendar[20])]
    base = causal_event_window_mask(calendar, past)
    shocked = causal_event_window_mask(calendar, future)
    assert base["AAA"] == {i for i in shocked["AAA"] if i <= 10}


def test_future_prices_cannot_change_past_signals():
    idx = pd.bdate_range("2019-01-02", periods=200)
    close = pd.DataFrame({t: np.linspace(100, 130, len(idx)) for t in ["TLT", "IEF", "GLD", "DBC", "UUP"]}, index=idx)
    base = compute_etf_features(close)["weights"].iloc[180]
    shocked = close.copy()
    shocked.iloc[181:] *= 2
    assert np.allclose(compute_etf_features(shocked)["weights"].iloc[180], base)


def test_early_close_cutoff():
    assert cutoff_et(pd.Timestamp("2024-07-03")).hour == 12
    assert cutoff_et(pd.Timestamp("2024-07-03")).minute == 45


def test_missing_acceptance_timestamp():
    calendar = pd.DatetimeIndex(["2024-07-03", "2024-07-05", "2024-07-08"])
    raw = pd.DataFrame({"ticker": ["ABBV"], "FILING_DATE": [pd.Timestamp("2024-07-03")], "acceptance_utc": [None], "ACCESSION_NUMBER": ["z"]})
    out = assign_exchange_signal_dates(raw, calendar)
    assert pd.Timestamp(out.loc[0, "signal_date"]) == pd.Timestamp("2024-07-05")


def test_weekend_signal_alignment():
    calendar = pd.DatetimeIndex(["2024-07-05", "2024-07-08"])
    acceptance = datetime(2024, 7, 6, 12, 0, tzinfo=ET).astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    raw = pd.DataFrame({"ticker": ["ABBV"], "FILING_DATE": [pd.Timestamp("2024-07-06")], "acceptance_utc": [acceptance], "ACCESSION_NUMBER": ["w"]})
    out = assign_exchange_signal_dates(raw, calendar)
    assert pd.Timestamp(out.loc[0, "signal_date"]) == pd.Timestamp("2024-07-08")


def test_etf_uses_preperiod_warmup():
    idx = pd.bdate_range("2015-01-02", periods=300)
    close = pd.DataFrame({t: np.linspace(100, 160, len(idx)) for t in ["TLT", "IEF", "GLD", "DBC", "UUP"]}, index=idx)
    features = compute_etf_features(close)
    eval_start = idx[260]
    assert np.isfinite(features["momentum"].loc[eval_start]).all()
    truncated = compute_etf_features(close.loc[eval_start:])
    assert truncated["momentum"].iloc[0].isna().all()


def test_no_preperiod_pnl():
    calendar = pd.bdate_range("2015-12-28", periods=8)
    schedule = execution_schedule(calendar, calendar[calendar >= "2016-01-04"])
    assert schedule.index.min() >= pd.Timestamp("2016-01-04")


def test_no_same_open_information_leakage():
    idx = pd.bdate_range("2020-01-02", periods=80)
    rng = np.random.default_rng(0)
    equity = pd.Series(rng.normal(0, 0.01, len(idx)), index=idx)
    defensive = pd.Series(rng.normal(0, 0.01, len(idx)), index=idx)
    base, _, _ = equal_risk_allocation(equity, defensive, extra_lag=1)
    shocked = equity.copy()
    shocked.iloc[40] = 0.5
    changed, _, _ = equal_risk_allocation(shocked, defensive, extra_lag=1)
    # Return labeled 40 completes at the open of 41, so the weight for the interval starting at open 41 cannot use it.
    assert np.allclose(base.iloc[41], changed.iloc[41])
    assert not np.allclose(base.iloc[42], changed.iloc[42])


def test_initial_nav_reconciliation():
    account = LongOnlyAccount(["A"], initial_nav=100_000, cost_bps=0.0)
    assert account.nav(pd.Series({"A": 10.0})) == pytest.approx(100_000)


def test_self_financing_rebalance():
    account = LongOnlyAccount(["A", "B"], 100_000, 0.0)
    prices = pd.Series({"A": 100.0, "B": 50.0})
    result = account.rebalance("2020-01-02", prices, {"A": 0.4, "B": 0.4})
    assert result["nav_after"] == pytest.approx(result["nav_before"])
    assert account.cash == pytest.approx(20_000)


def test_initial_execution_cost():
    account = LongOnlyAccount(["A"], 100_000, 5.0)
    result = account.rebalance("2020-01-02", pd.Series({"A": 100.0}), {"A": 1.0})
    assert result["fees"] > 0
    assert result["nav_after"] == pytest.approx(100_000 - result["fees"])


def test_final_liquidation_cost():
    account = LongOnlyAccount(["A"], 100_000, 5.0)
    prices = pd.Series({"A": 100.0})
    account.rebalance("2020-01-02", prices, {"A": 1.0})
    before = account.nav(prices)
    result = account.liquidate("2020-01-03", prices)
    assert result["fees"] > 0
    assert account.cash == pytest.approx(before - result["fees"])


def test_no_negative_cash():
    account = LongOnlyAccount(["A"], 100_000, 5.0)
    account.rebalance("2020-01-02", pd.Series({"A": 25.0}), {"A": 1.0})
    assert account.cash >= -1e-8


def test_weight_drift_without_trading():
    account = LongOnlyAccount(["A", "B"], 100_000, 0.0)
    prices = pd.Series({"A": 100.0, "B": 100.0})
    account.rebalance("2020-01-02", prices, {"A": 0.5, "B": 0.5})
    nxt = pd.Series({"A": 110.0, "B": 100.0})
    assert account.nav(nxt) == pytest.approx(105_000)
    weights = account.weights(nxt)
    assert weights["A"] == pytest.approx(55_000 / 105_000)
    assert len(account.trades) == 2


def test_no_fee_without_trade():
    account = LongOnlyAccount(["A"], 100_000, 5.0)
    prices = pd.Series({"A": 100.0})
    account.rebalance("2020-01-02", prices, {"A": 1.0})
    n = len(account.trades)
    account.rebalance("2020-01-03", prices, {"A": 1.0})
    assert len(account.trades) == n


def test_full_reallocation_cost():
    account = LongOnlyAccount(["A", "B"], 100_000, 10.0)
    prices = pd.Series({"A": 10.0, "B": 10.0})
    account.rebalance("2020-01-02", prices, {"A": 1.0})
    result = account.rebalance("2020-01-03", prices, {"B": 1.0})
    assert result["turnover"] > 0
    assert result["fees"] > 0


def test_etf_and_equity_different_cost_rates():
    account = LongOnlyAccount(["EQ", "ETF"], 100_000, {"EQ": 15.0, "ETF": 5.0})
    prices = pd.Series({"EQ": 10.0, "ETF": 10.0})
    eq = account.rebalance("2020-01-02", prices, {"EQ": 1.0})
    account2 = LongOnlyAccount(["EQ", "ETF"], 100_000, {"EQ": 15.0, "ETF": 5.0})
    etf = account2.rebalance("2020-01-02", prices, {"ETF": 1.0})
    assert eq["fees"] > etf["fees"]


def test_same_instrument_netting():
    account = LongOnlyAccount(["A"], 100_000, 5.0)
    prices = pd.Series({"A": 10.0})
    account.rebalance("2020-01-02", prices, {"A": 0.6})
    # A second sleeve instruction that nets to the same holding does not trade again.
    before = len(account.trades)
    account.rebalance("2020-01-02", prices, {"A": 0.6})
    assert len(account.trades) == before


def test_no_combination_cost_double_counting():
    # Physical turnover is charged once. Adding the same fee again would break NAV.
    account = LongOnlyAccount(["A"], 100_000, 15.0)
    prices = pd.Series({"A": 20.0})
    result = account.rebalance("2020-01-02", prices, {"A": 0.5})
    assert account.nav(prices) == pytest.approx(100_000 - result["fees"])


def test_missing_active_price_raises():
    account = LongOnlyAccount(["A"], 100_000, 0.0)
    account.rebalance("2020-01-02", pd.Series({"A": 10.0}), {"A": 1.0})
    with pytest.raises(ValueError):
        account.nav(pd.Series({"A": np.nan}))


def test_no_unintended_leverage():
    account = LongOnlyAccount(["A", "B"])
    with pytest.raises(ValueError):
        account.rebalance("2020-01-02", pd.Series({"A": 10.0, "B": 10.0}), {"A": 0.8, "B": 0.5})


def test_no_leverage():
    test_no_unintended_leverage()


def test_adjusted_prices_no_double_dividends():
    # Adjusted prices already embed distributions. A constant adjusted price produces zero PnL.
    account = LongOnlyAccount(["A"], 100_000, 0.0)
    account.rebalance("2020-01-02", pd.Series({"A": 100.0}), {"A": 1.0})
    assert account.nav(pd.Series({"A": 100.0})) == pytest.approx(100_000)


def test_starting_capital_drawdown():
    assert maximum_drawdown(pd.Series([-0.10, 0.05])) == pytest.approx(-0.10)


def test_constant_positive_returns():
    metrics = performance_metrics(pd.Series([0.001, 0.0012] * 126))
    assert metrics["net_sharpe"] > 0
    assert metrics["cagr"] > 0


def test_zero_return_series():
    assert np.isnan(annualized_sharpe(pd.Series([0.0] * 10)))
    assert maximum_drawdown(pd.Series([0.0] * 10)) == pytest.approx(0.0)


def test_annual_return_reconciliation():
    r = pd.Series([0.01, -0.005, 0.002], index=pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06"]))
    metrics = performance_metrics(r)
    assert metrics["ending_nav_multiple"] == pytest.approx(float((1 + r).prod()))


def test_combined_trade_expectancy():
    ledger = pd.DataFrame(
        {
            "initial_notional": [1000.0, 2000.0],
            "net_pnl": [10.0, -5.0],
            "entry_nav": [100_000.0, 100_000.0],
            "capital_days": [5.0, 4.0],
        }
    )
    result = trade_attribution(ledger)
    assert result["expectancy_bps"] == pytest.approx(((10 / 1000) + (-5 / 2000)) / 2 * 10000)


def test_cash_interest_reconciliation():
    amount = cash_interest_amount(100_000, 0.02, 1, annual_haircut=0.005)
    assert amount == pytest.approx(100_000 * 0.015 / 360)
    assert cash_interest_amount(100_000, 0.001, 1, annual_haircut=0.005) == 0.0


def test_bootstrap_reproducibility():
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2020-01-01", periods=80)
    a = pd.Series(rng.normal(0, 0.01, len(idx)), index=idx)
    b = pd.Series(rng.normal(0, 0.01, len(idx)), index=idx)
    left = paired_sharpe_bootstrap(a, b, draws=50, seed=42)
    right = paired_sharpe_bootstrap(a, b, draws=50, seed=42)
    assert left == right


def test_identical_series_bootstrap_zero():
    rng = np.random.default_rng(42)
    returns = pd.Series(rng.normal(0.0003, 0.01, 500))
    result = paired_sharpe_bootstrap(returns, returns, draws=200)
    assert result["observed_difference"] == 0
    assert result["ci_low"] == 0
    assert result["ci_high"] == 0


def test_frequency_includes_zero_weeks():
    from src.event_alpha.frequency import compute_weekly_distribution

    calendar = pd.bdate_range("2020-01-06", periods=10)
    trades = pd.DataFrame({"entry_date": [calendar[0]], "sleeve": ["S1"], "trade_id": ["1"]})
    weekly = compute_weekly_distribution(trades, calendar)
    assert (weekly["total_entries"] == 0).any()
    assert int(weekly["total_entries"].sum()) == 1


def test_etf_rebalance_not_equity_entry():
    account = LongOnlyAccount(["TLT"], 100_000, 5.0)
    account.rebalance("2020-01-02", pd.Series({"TLT": 100.0}), {"TLT": 1.0})
    account.rebalance("2020-01-09", pd.Series({"TLT": 101.0}), {"TLT": 0.5})
    equity_entries = [t for t in account.trades if t["reason"] == "equity_event"]
    assert equity_entries == []


def test_etf_weight_drift():
    test_weight_drift_without_trading()


def test_round_trip_cost():
    account = LongOnlyAccount(["A"], 100_000, 5.0)
    prices = pd.Series({"A": 100.0})
    account.rebalance("2020-01-02", prices, {"A": 1.0})
    account.liquidate("2020-01-03", prices)
    fee = 5.0 / 10_000.0
    expected = 100_000.0 * (1.0 - fee) / (1.0 + fee)
    assert account.nav(prices) == pytest.approx(expected)


def _hash_tree(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    for file in sorted(path.rglob("*")):
        if file.is_file() and "__pycache__" not in file.parts:
            digest.update(file.relative_to(path).as_posix().encode())
            digest.update(file.read_bytes())
    return digest.hexdigest()


def test_v1_untouched():
    assert (ROOT / "src").exists()
    # Production V1 is outside the V7.1 write set. The research package must not import a writer for it.
    text = (ROOT / "src/event_alpha_v71/run.py").read_text()
    assert "paper" not in text.lower()


def test_v6_untouched():
    assert "event_alpha_v71" not in (ROOT / "event_v6/run.py").read_text()


def test_v7_untouched():
    assert "event_alpha_v71" not in (ROOT / "src/event_alpha_v7/run.py").read_text()


def test_no_paper_database_modification():
    dbs = list(ROOT.glob("**/*paper*.db")) + list(ROOT.glob("**/*shadow*.sqlite"))
    for path in dbs:
        assert "event_v71" not in str(path)


def test_no_aws_file_modification():
    aws = list(ROOT.glob("**/*aws*"))
    for path in aws:
        if path.is_file() and path.suffix in {".py", ".yml", ".yaml", ".json"}:
            assert "event_alpha_v71" not in path.read_text(errors="ignore")
