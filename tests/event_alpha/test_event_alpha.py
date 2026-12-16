"""Unit & causality tests for the Event Alpha Engine (SEC Form 4, signals, overlapping engine)."""

from __future__ import annotations

from datetime import time as dt_time

import numpy as np
import pandas as pd
import pytest

from src.event_alpha.config import EventAlphaConfig
from src.event_alpha.portfolio import simulate_overlapping_events
from src.event_alpha.sec_form4 import assign_causal_signal_dates, resolve_amendments_and_duplicates
from src.event_alpha.signals import (
    EventCandidate,
    generate_abnormal_volume_events,
    generate_form4_cluster_events,
    generate_industry_dislocation_events,
)


def test_sec_form4_amendment_dedup_and_timestamp_causality():
    cal = pd.date_range("2024-06-03", "2024-06-14", freq="B")
    df = pd.DataFrame(
        [
            # Original filing before 15:45 ET -> available same day (2024-06-03)
            {
                "ACCESSION_NUMBER": "0001",
                "NONDERIV_TRANS_SK": 1,
                "DOCUMENT_TYPE": "4",
                "FILING_DATE": pd.Timestamp("2024-06-03"),
                "TRANS_DATE": pd.Timestamp("2024-06-01"),
                "ticker": "XOM",
                "RPTOWNERCIK": 101,
                "TRANS_CODE": "P",
                "TRANS_SHARES": 1000.0,
                "TRANS_PRICEPERSHARE": 110.0,
                "dollar_value": 110_000.0,
                "acceptance_utc": "2024-06-03T18:00:00Z",  # 14:00 EDT < 15:45
            },
            # Exact duplicate row -> removed
            {
                "ACCESSION_NUMBER": "0001",
                "NONDERIV_TRANS_SK": 1,
                "DOCUMENT_TYPE": "4",
                "FILING_DATE": pd.Timestamp("2024-06-03"),
                "TRANS_DATE": pd.Timestamp("2024-06-01"),
                "ticker": "XOM",
                "RPTOWNERCIK": 101,
                "TRANS_CODE": "P",
                "TRANS_SHARES": 1000.0,
                "TRANS_PRICEPERSHARE": 110.0,
                "dollar_value": 110_000.0,
                "acceptance_utc": "2024-06-03T18:00:00Z",
            },
            # Filing AFTER 15:45 ET on 2024-06-04 -> must shift to 2024-06-05!
            {
                "ACCESSION_NUMBER": "0002",
                "NONDERIV_TRANS_SK": 2,
                "DOCUMENT_TYPE": "4/A",
                "FILING_DATE": pd.Timestamp("2024-06-04"),
                "TRANS_DATE": pd.Timestamp("2024-06-03"),
                "ticker": "XOM",
                "RPTOWNERCIK": 202,
                "TRANS_CODE": "P",
                "TRANS_SHARES": 1500.0,
                "TRANS_PRICEPERSHARE": 110.0,
                "dollar_value": 165_000.0,
                "acceptance_utc": "2024-06-04T21:15:00Z",  # 17:15 EDT >= 15:45
            },
        ]
    )

    clean = resolve_amendments_and_duplicates(df)
    assert len(clean) == 2

    causal = assign_causal_signal_dates(clean, cal, cutoff_et=dt_time(15, 45))
    dates_by_acc = dict(zip(causal["ACCESSION_NUMBER"], causal["signal_date"]))
    assert dates_by_acc["0001"] == pd.Timestamp("2024-06-03")
    assert dates_by_acc["0002"] == pd.Timestamp("2024-06-05")


def test_overlapping_portfolio_caps_and_next_open_execution():
    cal = pd.date_range("2024-01-02", periods=30, freq="B")
    # 20 tickers across 4 sectors
    tickers = ["XOM", "CVX", "COP", "SLB", "EOG", "JPM", "BAC", "WFC", "GS", "MS", "AAPL", "MSFT", "NVDA", "AVGO", "ORCL", "UNH", "JNJ", "LLY", "ABBV", "MRK"]
    opens = pd.DataFrame(100.0, index=cal, columns=tickers)
    # Ticker XOM doubles on bar 2 open -> open[2]/open[1] - 1 = +100% if entered at bar 1 open (signal bar 0)
    opens.loc[cal[2]:, "XOM"] = 110.0

    cfg = EventAlphaConfig(one_way_cost_bps=10.0)
    from src.event_alpha.config import TICKER_TO_SECTOR

    # Submit 20 overlapping events on signal_date cal[0] (including 5 Energy names to test 30% sector cap!)
    events = [
        EventCandidate(
            sleeve="S2_abn_vol_cont",
            ticker=t,
            sector=TICKER_TO_SECTOR[t],
            signal_date=cal[0],
            hold_bars=5,
            score=float(20 - idx),
            reason="test",
        )
        for idx, t in enumerate(tickers)
    ]

    res = simulate_overlapping_events(events, opens, cfg, nominal_lot_weight=0.08)
    daily = res["daily"]
    trades = res["trades"]

    # Bar 0 (entry doesn't start until bar 1 open): zero exposure on signal_date cal[0]
    assert daily.loc[cal[0], "active_positions"] == 0
    assert (daily["gross_exposure"] <= cfg.max_gross_exposure + 1e-9).all()
    assert (daily["active_positions"] <= cfg.max_concurrent_positions).all()
    assert (trades["weight"] <= cfg.max_position_weight + 1e-9).all()

    # Energy sector exposure <= 30% (at nominal 8%, max 3 Energy names allowed -> 24% <= 30%)
    energy_trades = trades[trades["sector"] == "Energy"]
    assert energy_trades["weight"].sum() <= cfg.max_sector_exposure + 1e-9

    # Verify Next-Open accounting on XOM: entry at cal[1] open (100.0), exit at cal[6] open (110.0) -> +10% gross
    xom_trade = trades[trades["ticker"] == "XOM"].iloc[0]
    assert xom_trade["entry_date"] == str(cal[1].date())
    assert xom_trade["entry_open"] == 100.0
    assert xom_trade["exit_open"] == 110.0
    assert np.isclose(xom_trade["gross_ret"], 0.10, atol=1e-9)
    assert np.isclose(xom_trade["net_ret"], 0.10 - 0.0020, atol=1e-9)


def test_event_generators_causal_truncation_invariance():
    rng = np.random.default_rng(123)
    cal = pd.date_range("2022-01-03", periods=140, freq="B")
    cols = ["XOM", "CVX", "XLE", "SPY"]
    close = pd.DataFrame(100.0 + rng.normal(0.0, 1.0, (len(cal), len(cols))).cumsum(axis=0), index=cal, columns=cols).clip(lower=10.0)
    open_ = close * 0.998
    high = close * 1.02
    low = close * 0.98
    vol = pd.DataFrame(2_000_000.0 + rng.uniform(0.0, 500_000.0, (len(cal), len(cols))), index=cal, columns=cols)
    vol.iloc[80, 0] = 20_000_000.0
    close.iloc[80, 0] = close.iloc[79, 0] * 1.05
    high.iloc[80, 0] = close.iloc[80, 0] * 1.002

    eq_cols = ["XOM", "CVX"]
    elig = pd.DataFrame(True, index=cal, columns=eq_cols)
    panels = {"open": open_, "high": high, "low": low, "close": close, "volume": vol, "eligible": elig}

    ev_full = generate_abnormal_volume_events(panels, vol_z_thresh=2.0, hold_bars=5)
    ev_ind_full = generate_industry_dislocation_events(panels, z_thresh=1.5, hold_bars=5)

    cutoff = cal[95]
    panels_trunc = {k: v.loc[:cutoff].copy() for k, v in panels.items()}
    ev_trunc = generate_abnormal_volume_events(panels_trunc, vol_z_thresh=2.0, hold_bars=5)
    ev_ind_trunc = generate_industry_dislocation_events(panels_trunc, z_thresh=1.5, hold_bars=5)

    assert [(e.signal_date, e.ticker, round(e.score, 6)) for e in ev_full if e.signal_date <= cutoff] == [
        (e.signal_date, e.ticker, round(e.score, 6)) for e in ev_trunc
    ]
    assert [(e.signal_date, e.ticker, round(e.score, 6)) for e in ev_ind_full if e.signal_date <= cutoff] == [
        (e.signal_date, e.ticker, round(e.score, 6)) for e in ev_ind_trunc
    ]
