"""Causal next-execution targets. Historical events warm risk only."""

from __future__ import annotations

import pandas as pd

from src.event_alpha.config import EQUITY_UNIVERSE, EventAlphaConfig
from src.event_alpha.portfolio import simulate_overlapping_events
from src.event_alpha_v71.trend import decision_targets, execution_schedule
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


def plan_lots(events, opens, calendar, extend_through=None):
    """Plan funded lots on the observed calendar.

    A live decision may append only the known next execution session so a
    last-session signal can enter at the following open. Historical replay
    must not invent sessions past the research calendar.
    """
    calendar = pd.DatetimeIndex(calendar).sort_values().unique()
    extended = calendar
    if extend_through is not None and len(calendar) and pd.Timestamp(extend_through) > pd.Timestamp(calendar[-1]):
        future = xnys_calendar(pd.Timestamp(calendar[-1]) + pd.Timedelta(days=1), pd.Timestamp(extend_through) + pd.Timedelta(days=7))
        extra = [day for day in future if pd.Timestamp(calendar[-1]) < day <= pd.Timestamp(extend_through)]
        extended = pd.DatetimeIndex(list(calendar) + extra)
    frame = opens.reindex(extended)
    if extend_through is not None and len(extended) > len(calendar):
        # Eligibility only: the appended session has no observed open yet.
        # Share execution later uses the real opening print.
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
        extend_through = session if len(work_calendar) and session > pd.Timestamp(work_calendar[-1]) else None
        planned = plan_lots(work_events, opens, work_calendar, extend_through=extend_through)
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
    """ETF target executable at next_exec, using closes only through last_session.

    The next session is appended to the schedule calendar so a week-end decision
    can execute on the following open. No future close is introduced.
    """
    last_session = pd.Timestamp(last_session)
    next_exec = pd.Timestamp(next_exec)
    hist = closes.loc[:last_session, list(ORIGINAL_ETFS)]
    if hist.empty:
        raise ValueError("No ETF closes available through the decision session")
    decided = decision_targets(hist)
    schedule_calendar = hist.index.union(pd.DatetimeIndex([next_exec])).sort_values()
    schedule = execution_schedule(schedule_calendar, schedule_calendar, delay_bars=0)
    current = pd.Series(0.0, index=list(ORIGINAL_ETFS))
    for dt in schedule_calendar:
        row = schedule.loc[dt]
        if bool(row["execute"]) and pd.notna(row["decision_date"]):
            decision = pd.Timestamp(row["decision_date"])
            if decision not in decided.index:
                raise RuntimeError(f"ETF decision {decision.date()} is unavailable")
            current = decided.loc[decision, list(ORIGINAL_ETFS)].astype(float)
        if pd.Timestamp(dt) == next_exec:
            return current
    raise RuntimeError("Next ETF execution session was not on the schedule calendar")


def next_allocation(equity_returns, defensive_returns, next_exec):
    """Equal-risk allocation for the next execution, using completed returns only.

    extra_lag=1 means the execution-session weight depends on returns completed
    before that session. A copied future return is not inserted.
    """
    equity_returns = equity_returns.astype(float)
    defensive_returns = defensive_returns.astype(float)
    next_exec = pd.Timestamp(next_exec)
    equity_returns = equity_returns.loc[equity_returns.index < next_exec]
    defensive_returns = defensive_returns.loc[defensive_returns.index < next_exec]
    if not equity_returns.index.equals(defensive_returns.index):
        raise ValueError("Component calendars differ")
    if equity_returns.empty:
        raise ValueError("No completed sleeve returns before execution")
    # Index anchor only. extra_lag=1 shifts by two sessions, so this placeholder
    # cannot enter the execution-session volatility estimate.
    anchor_eq = pd.concat([equity_returns, pd.Series({next_exec: 0.0})]).sort_index()
    anchor_def = pd.concat([defensive_returns, pd.Series({next_exec: 0.0})]).sort_index()
    allocation, _, _ = calculate_allocation(anchor_eq, anchor_def)
    alt_eq = pd.concat([equity_returns, pd.Series({next_exec: 1.0})]).sort_index()
    alt_def = pd.concat([defensive_returns, pd.Series({next_exec: -1.0})]).sort_index()
    alternate, _, _ = calculate_allocation(alt_eq, alt_def)
    if abs(float(allocation.loc[next_exec, "equity"]) - float(alternate.loc[next_exec, "equity"])) > 1e-12:
        raise RuntimeError("Execution allocation depends on an unobserved return")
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
