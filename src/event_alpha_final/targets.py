"""Causal next-execution targets. Historical events warm risk only."""

from __future__ import annotations

import pandas as pd

from src.event_alpha.config import EQUITY_UNIVERSE, EventAlphaConfig
from src.event_alpha.portfolio import simulate_overlapping_events
from src.event_alpha_v71.run import etf_target_on_eval
from src.event_alpha_v8.etf import ORIGINAL_ETFS
from src.event_alpha_final.account import combination_target
from src.event_alpha_final.accounting import complete_target_weights
from src.event_alpha_final.allocation import calculate_allocation
from src.event_alpha_final.execution import next_session, xnys_calendar

CFG = EventAlphaConfig()


def eligible_session(signal_date, calendar):
    calendar = pd.DatetimeIndex(calendar).sort_values()
    signal = pd.Timestamp(signal_date).normalize()
    pos = calendar.searchsorted(signal, side="right")
    if pos >= len(calendar):
        return None
    return pd.Timestamp(calendar[pos])


def forward_events(events, activation, calendar):
    activation = pd.Timestamp(activation).normalize()
    kept = []
    for event in events:
        entry = eligible_session(event.signal_date, calendar)
        if entry is None:
            continue
        if entry <= activation:
            continue
        kept.append(event)
    return kept


def extend_calendar(calendar, extra_sessions=62):
    calendar = pd.DatetimeIndex(calendar).sort_values().unique()
    last = pd.Timestamp(calendar[-1])
    future = xnys_calendar(last + pd.Timedelta(days=1), last + pd.Timedelta(days=extra_sessions * 2))
    future = [day for day in future if day > last][:extra_sessions]
    return pd.DatetimeIndex(list(calendar) + future)


def plan_lots(events, opens, calendar):
    """Plan lots on an extended calendar so a last-day signal can enter next session."""
    extended = extend_calendar(calendar)
    frame = opens.reindex(extended)
    frame = frame.ffill()
    if not events:
        return [], extended, {"trades": None}
    sim = simulate_overlapping_events(events, frame, CFG, delay_bars=0)
    trades = sim["trades"]
    lots = []
    if trades is None or trades.empty:
        return lots, extended, sim
    pos = {pd.Timestamp(day): i for i, day in enumerate(extended)}
    for row in trades.itertuples(index=False):
        entry = pd.Timestamp(row.entry_date)
        if entry not in pos:
            continue
        lots.append(
            {
                "trade_id": str(row.trade_id),
                "ticker": str(row.ticker),
                "sleeve": str(row.sleeve),
                "entry_session": str(entry.date()),
                "exit_session": str(pd.Timestamp(row.exit_date).date()) if pd.Timestamp(row.exit_date) in pos else None,
                "entry_idx": pos[entry],
                "hold_bars": int(getattr(row, "hold_bars", 0) or 0),
                "base_weight": float(row.weight),
            }
        )
    # Reconstruct intended hold from sleeve defaults when the research simulator truncated the exit.
    return lots, extended, sim


def equity_weights_for_session(events, opens, calendar, session, scale, activation=None, cold_start=False, planned=None):
    session = pd.Timestamp(session).normalize()
    work_events = list(events)
    work_calendar = pd.DatetimeIndex(calendar)
    if planned is None:
        if cold_start:
            extended_for_eligibility = extend_calendar(work_calendar)
            work_events = forward_events(work_events, activation, extended_for_eligibility)
        planned = plan_lots(work_events, opens, work_calendar)
    lots, extended, sim = planned
    names = [ticker for ticker in EQUITY_UNIVERSE if ticker in opens.columns]
    weights = pd.Series(0.0, index=names)
    scale_value = float(scale)
    session_pos = {pd.Timestamp(day): i for i, day in enumerate(extended)}
    if session not in session_pos:
        return weights, lots
    i = session_pos[session]
    trades = sim["trades"]
    if trades is None or trades.empty:
        return weights, lots
    for row in trades.itertuples(index=False):
        entry = pd.Timestamp(row.entry_date)
        ticker = str(row.ticker)
        if ticker not in weights.index or entry not in session_pos:
            continue
        entry_i = session_pos[entry]
        sleeve = str(row.sleeve)
        intended = 60 if "S1" in sleeve or "form4" in sleeve else 20
        exit_i = entry_i + intended
        if entry_i <= i < exit_i and ticker in weights.index:
            weights[ticker] += float(row.weight) * scale_value
    return weights, lots


def next_etf_targets(closes, last_session, next_exec):
    calendar = pd.DatetimeIndex([pd.Timestamp(next_exec)])
    # Include history through last_session so the weekly decision is known.
    hist = closes.loc[: pd.Timestamp(last_session)]
    targets = etf_target_on_eval(hist, pd.DatetimeIndex(list(hist.index[-5:]) + [pd.Timestamp(next_exec)]))
    return targets.loc[pd.Timestamp(next_exec), ORIGINAL_ETFS]


def next_allocation(equity_returns, defensive_returns, next_exec):
    equity_returns = equity_returns.astype(float)
    defensive_returns = defensive_returns.astype(float)
    next_exec = pd.Timestamp(next_exec)
    if next_exec not in equity_returns.index:
        equity_returns = pd.concat([equity_returns, pd.Series({next_exec: float(equity_returns.iloc[-1])})]).sort_index()
        defensive_returns = pd.concat([defensive_returns, pd.Series({next_exec: float(defensive_returns.iloc[-1])})]).sort_index()
    allocation, _, _ = calculate_allocation(equity_returns, defensive_returns)
    return allocation.loc[next_exec]


def build_next_execution_targets(
    events,
    panels,
    equity_returns,
    defensive_returns,
    etf_closes,
    scale,
    last_session,
    next_exec,
    activation,
    existing_positions,
    cold_start=True,
    planned=None,
):
    last_session = pd.Timestamp(last_session)
    next_exec = pd.Timestamp(next_exec)
    equity_opens = panels["open"][[ticker for ticker in EQUITY_UNIVERSE if ticker in panels["open"].columns]]
    eq_weights, lots = equity_weights_for_session(
        events,
        equity_opens,
        panels["open"].index,
        next_exec,
        scale,
        activation=activation,
        cold_start=cold_start,
        planned=planned,
    )
    etf = next_etf_targets(etf_closes, last_session, next_exec)
    alloc = next_allocation(equity_returns, defensive_returns, next_exec)
    combined = combination_target(
        eq_weights.reindex(equity_opens.columns).fillna(0.0).to_numpy(),
        etf.reindex(ORIGINAL_ETFS).fillna(0.0).to_numpy(),
        float(alloc["equity"]),
        float(alloc["defensive"]),
    )
    names = list(equity_opens.columns) + list(ORIGINAL_ETFS)
    desired = {name: float(weight) for name, weight in zip(names, combined)}
    targets = complete_target_weights(existing_positions, desired)
    return {
        "targets": targets,
        "equity_weights": eq_weights,
        "etf_targets": etf,
        "allocation": alloc,
        "lots": lots,
        "decision_session": str(last_session.date()),
        "execution_session": str(next_exec.date()),
    }
