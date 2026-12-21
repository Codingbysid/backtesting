"""Shared research inputs. Prior source files are read, not modified."""

from __future__ import annotations

import pandas as pd

from event_v6.run import evaluate
from scripts.event_alpha.run_v5_alpha import _replay_long
from src.event_alpha.config import EventAlphaConfig
from src.event_alpha_v7.benchmark import build_v6_f, load_inputs
from src.event_alpha_v71.data import load_full_etf_history, verify_cache_hashes
from src.event_alpha_v71.run import etf_target_on_eval
from src.event_alpha_v72.cash import cash_and_benchmark_returns, load_known_rates
from src.event_alpha_v72.config import EQUITY_COST_BPS, ETF_COST_BPS, ROOT
from src.event_alpha_v72.portfolio import applied_equity_weights
from src.event_alpha_v8.etf import ORIGINAL_ETFS
from src.event_alpha_v8.membership import date_added_eligible
from src.event_alpha_v81.etf_returns import constant_weight_sleeve_returns, share_account_sleeve_returns

CFG = EventAlphaConfig()


def cost_map(equity_names, etf_names, multiplier=1.0):
    mapping = {ticker: EQUITY_COST_BPS * multiplier for ticker in equity_names}
    mapping.update({ticker: ETF_COST_BPS * multiplier for ticker in etf_names})
    return mapping


def combined_opens(panels, equity_names, opens_full, etf_names, calendar):
    frame = panels["open"][equity_names].copy()
    for ticker in etf_names:
        frame[ticker] = opens_full[ticker].reindex(calendar)
    return frame


def load_research_inputs(date_added=False):
    verify_cache_hashes()
    bundle = load_inputs()
    panels = bundle["panels"]
    calendar = panels["open"].index
    corr = build_v6_f(bundle, corrected=True)
    events = corr["events"]
    quality = "SURVIVOR_UNIVERSE"
    if date_added:
        universe = pd.read_csv(ROOT / "outputs/event_alpha_v5/universe_sp500.csv")
        added = {str(row.ticker): pd.to_datetime(row.date_added, errors="coerce") for row in universe.itertuples(index=False)}
        events = [event for event in events if date_added_eligible(event.ticker, event.signal_date, added)]
        quality = "PARTIAL_POINT_IN_TIME"
    metrics, lots, weeks, daily = evaluate(panels, events)
    replay = _replay_long(events, panels, CFG, 0.08)
    weights = applied_equity_weights(replay, panels["open"])
    used = [column for column in weights.columns if float(weights[column].abs().sum()) > 0]
    weights = weights[used]
    opens_full, closes_full = load_full_etf_history()
    etf_targets = etf_target_on_eval(closes_full, calendar)
    share_ret = share_account_sleeve_returns(opens_full, closes_full, calendar)
    constant_ret = constant_weight_sleeve_returns(opens_full.reindex(calendar), etf_targets)
    known = load_known_rates(calendar)
    rf = cash_and_benchmark_returns(known, calendar)
    signal_dates = {}
    if "trade_id" in lots.columns and "signal_date" in lots.columns:
        signal_dates = {str(row.trade_id): row.signal_date for row in lots.itertuples(index=False)}
    spy = (panels["open"]["SPY"].shift(-1) / panels["open"]["SPY"] - 1.0).reindex(calendar).fillna(0.0)
    instrument_opens = combined_opens(panels, used, opens_full, ORIGINAL_ETFS, calendar)
    instrument_returns = instrument_opens.pct_change(fill_method=None)
    return {
        "panels": panels,
        "calendar": calendar,
        "events": events,
        "metrics": metrics,
        "lots": lots,
        "weeks": weeks,
        "equity_returns": daily,
        "replay": replay,
        "plans": replay["plans"],
        "scale": replay["replay"]["daily"]["scale"].reindex(calendar),
        "equity_weights": weights,
        "used": used,
        "opens_full": opens_full,
        "closes_full": closes_full,
        "etf_targets": etf_targets,
        "share_returns": share_ret,
        "constant_returns": constant_ret,
        "known_rates": known,
        "risk_free": rf["risk_free_return"],
        "signal_dates": signal_dates,
        "spy": spy,
        "opens": instrument_opens,
        "instrument_returns": instrument_returns,
        "quality": quality,
        "etf_names": list(ORIGINAL_ETFS),
    }
