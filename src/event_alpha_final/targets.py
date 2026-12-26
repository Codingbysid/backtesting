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
import numpy as np

CFG = EventAlphaConfig()
VOL_LOOKBACK = 20
VOL_MIN_OBS = 8


def _causal_forecast_vol(history: list[float], lookback: int = VOL_LOOKBACK, min_obs: int = VOL_MIN_OBS) -> float:
    if len(history) < min_obs:
        return float("nan")
    window = np.asarray(history[-lookback:], dtype=float)
    return float(np.std(window, ddof=1) * np.sqrt(252.0))


def independent_causal_scale_series(
    events,
    opens: pd.DataFrame,
    calendar: pd.DatetimeIndex,
    vol_target: float = 0.08,
    lookback: int = VOL_LOOKBACK,
    min_obs: int = VOL_MIN_OBS,
) -> pd.DataFrame:
    """Independently reconstruct equity volatility scale without precomputed replay outputs.

    Returns a DataFrame indexed by `calendar` with:
      - canonical_scale: uses open-to-open returns up to opens[i] (historical CANONICAL_REPLAY)
      - preopen_scale:   uses open-to-open returns up to opens[i-1] ONLY (strictly PREOPEN_FIXED)
      - postopen_scale:  same value as canonical_scale, flagged observable only after opens[i]
      - active_lots:     number of active funded lots at session i
      - has_entry:       True if >= 1 lot enters at session i
      - has_exit:        True if >= 1 lot exits at session i
    """
    calendar = pd.DatetimeIndex(calendar).sort_values().unique()
    eq_cols = [t for t in EQUITY_UNIVERSE if t in opens.columns]
    eq_opens = opens.reindex(calendar)[eq_cols]
    lots, extended, _ = plan_lots(events, eq_opens, calendar)
    by_entry: dict[int, list[dict]] = {}
    for lot in lots:
        by_entry.setdefault(int(lot["entry_idx"]), []).append(lot)

    active: dict[str, dict] = {}
    locked: dict[str, float] = {}
    unscaled_hist: list[float] = []
    n = len(calendar)
    rows = []

    for i, dt in enumerate(calendar):
        # Mirror replay_lots exit semantics: exit if i >= exit_idx or last bar
        exiting = []
        for tid, lot in active.items():
            exit_session = lot.get("exit_session")
            if exit_session is not None:
                exit_pos = extended.searchsorted(pd.Timestamp(exit_session))
            else:
                exit_pos = int(lot["entry_idx"]) + (60 if "S1" in lot["sleeve"] or "form4" in lot["sleeve"] else 20)
            if i >= exit_pos or i == n - 1:
                exiting.append(tid)
        for tid in exiting:
            active.pop(tid, None)
            locked.pop(tid, None)

        entered = 0
        if i < n - 1:
            for lot in by_entry.get(i, []):
                weight = min(CFG.max_position_weight, float(lot["base_weight"]))
                if weight <= 1e-6:
                    continue
                active[lot["trade_id"]] = lot
                locked[lot["trade_id"]] = weight
                entered += 1

        # Pre-open scale uses returns completed strictly BEFORE opens[i] (i.e. ending at opens[i-1]).
        preopen_hist = unscaled_hist[:-1] if len(unscaled_hist) >= 1 else []
        preopen_vol = _causal_forecast_vol(preopen_hist, lookback=lookback, min_obs=min_obs)
        preopen_scale = min(1.0, vol_target / preopen_vol) if (np.isfinite(preopen_vol) and preopen_vol > 1e-8) else 1.0

        # Canonical/post-open scale includes raw_bar[i-1], which needs opens[i] / opens[i-1] - 1.
        canon_vol = _causal_forecast_vol(unscaled_hist, lookback=lookback, min_obs=min_obs)
        canon_scale = min(1.0, vol_target / canon_vol) if (np.isfinite(canon_vol) and canon_vol > 1e-8) else 1.0

        raw_bar = 0.0
        if i < n - 1:
            for tid, lot in active.items():
                tk = lot["ticker"]
                o0 = float(eq_opens.at[calendar[i], tk])
                o1 = float(eq_opens.at[calendar[i + 1], tk])
                r = (o1 / o0 - 1.0) if (np.isfinite(o0) and o0 > 0 and np.isfinite(o1) and o1 > 0) else 0.0
                raw_bar += locked.get(tid, 0.0) * r
        unscaled_hist.append(raw_bar)

        rows.append({
            "session": dt,
            "canonical_scale": float(canon_scale),
            "preopen_scale": float(preopen_scale),
            "postopen_scale": float(canon_scale),
            "active_lots": int(len(active)),
            "has_entry": bool(entered > 0),
            "has_exit": bool(len(exiting) > 0),
        })

    return pd.DataFrame(rows).set_index("session")


def compare_volatility_scales(
    precomputed_scale: pd.Series,
    recon_df: pd.DataFrame,
    etf_exec_dates: set[pd.Timestamp] | None = None,
    min_sessions: int = 30,
) -> pd.DataFrame:
    """Compare precomputed, causally reconstructed, pre-open, and post-open scales across regimes."""
    etf_exec_dates = etf_exec_dates or set()
    df = recon_df.copy()
    df["precomputed_scale"] = precomputed_scale.reindex(df.index).astype(float)
    df["diff_canon_vs_precomp"] = (df["canonical_scale"] - df["precomputed_scale"]).abs()
    df["diff_preopen_vs_canon"] = (df["preopen_scale"] - df["canonical_scale"]).abs()
    df["is_etf_rebal"] = df.index.isin(etf_exec_dates)
    df["is_vol_spike"] = df["diff_preopen_vs_canon"] > 0.01
    # Holiday-shortened week: ISO week has < 5 sessions
    iso = df.index.isocalendar()
    week_counts = pd.Series(1, index=df.index).groupby([iso.year, iso.week]).transform("sum")
    df["is_holiday_week"] = week_counts < 5
    df["is_cash_only"] = df["active_lots"] == 0

    chosen: list[pd.Timestamp] = []
    for mask_col in ("is_etf_rebal", "has_entry", "has_exit", "is_vol_spike", "is_holiday_week", "is_cash_only"):
        cands = df.index[df[mask_col]].tolist()
        for dt in cands[-8:]:
            if dt not in chosen:
                chosen.append(dt)
    if len(chosen) < min_sessions:
        for dt in df.index[-min_sessions * 2:]:
            if dt not in chosen:
                chosen.append(dt)
            if len(chosen) >= min_sessions:
                break
    chosen = sorted(chosen)
    sub = df.loc[chosen].copy()

    def _classify(row) -> str:
        if row["diff_canon_vs_precomp"] > 1e-9:
            return "IMPLEMENTATION_DEFECT"
        if row["diff_preopen_vs_canon"] > 1e-12:
            return "EXECUTION_ASSUMPTION_DIFFERENCE"
        return "IDENTICAL"

    sub["classification"] = sub.apply(_classify, axis=1)
    return sub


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
