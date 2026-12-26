"""Production decision generation from a point-in-time data slice."""

from __future__ import annotations

import pandas as pd

from event_v6.run import evaluate
from scripts.event_alpha.run_v5_alpha import _replay_long
from src.event_alpha.config import EventAlphaConfig
from src.event_alpha_v7.timestamps import assign_exchange_signal_dates
from src.event_alpha_v81.etf_returns import share_account_sleeve_returns
from src.event_alpha_final.defensive import defensive_targets
from src.event_alpha_final.signals import generate_equity_events
from src.event_alpha_final.targets import build_next_execution_targets

CFG = EventAlphaConfig()


def slice_panels(panels, asof):
    asof = pd.Timestamp(asof).normalize()
    out = {}
    for key, frame in panels.items():
        if hasattr(frame, "loc"):
            out[key] = frame.loc[:asof].copy()
        else:
            out[key] = frame
    return out


def build_asof_inputs(panels, form4, earnings, etf_opens, etf_closes, asof, precomputed=None):
    panels = slice_panels(panels, asof)
    calendar = panels["open"].index
    if precomputed is None:
        earn = assign_exchange_signal_dates(earnings, calendar)
        form4_asof = assign_exchange_signal_dates(form4, calendar)
        bundle = {
            "panels": panels,
            "form4": form4_asof[form4_asof.ticker.isin(panels["eligible"].columns)].copy() if "ticker" in form4_asof.columns else form4_asof,
            "earn_v6": earn,
            "earn_raw": earn,
            "wide_calendar": calendar,
            "files": [],
        }
        built = generate_equity_events(bundle, corrected=True)
        events = built["events"]
        _, _, _, daily = evaluate(panels, events)
        replay = _replay_long(events, panels, CFG, 0.08)
        scale = float(replay["replay"]["daily"]["scale"].reindex(calendar).iloc[-1])
    else:
        # Signals are causal: an event dated t uses only information available by t.
        events = [event for event in precomputed["events"] if pd.Timestamp(event.signal_date) <= pd.Timestamp(asof)]
        built = {"events": events, "s1": [], "s2_f": [], "s4": []}
        daily = precomputed["equity_returns"].reindex(calendar).fillna(0.0)
        # Decision-time scale is the last scale whose interval has completed.
        # The execution-session scale is applied only after that open is known.
        scale = float(precomputed["scale"].reindex(calendar).iloc[-1])
    etf_closes = etf_closes.loc[: pd.Timestamp(asof)]
    etf_opens = etf_opens.loc[: pd.Timestamp(asof)]
    if precomputed is not None and "share_returns" in precomputed:
        share = precomputed["share_returns"].reindex(calendar).fillna(0.0)
    else:
        share = share_account_sleeve_returns(etf_opens, etf_closes, calendar)
    return {
        "panels": panels,
        "calendar": calendar,
        "events": events,
        "built": built,
        "equity_returns": daily,
        "share_returns": share,
        "closes_full": etf_closes,
        "scale": scale,
        "scale_series": precomputed["scale"] if precomputed is not None else replay["replay"]["daily"]["scale"],
        "etf_targets": defensive_targets(etf_closes, calendar),
    }


def generate_next_targets(asof_inputs, next_exec, activation, existing_positions, cold_start=True, planned=None, execution_scale=None):
    last = pd.Timestamp(asof_inputs["calendar"][-1])
    next_exec = pd.Timestamp(next_exec)
    if execution_scale is None:
        if next_exec in asof_inputs["calendar"] and "scale_series" in asof_inputs and next_exec in asof_inputs["scale_series"].index:
            execution_scale = float(asof_inputs["scale_series"].loc[next_exec])
        else:
            execution_scale = float(asof_inputs["scale"])
    return build_next_execution_targets(
        asof_inputs["events"],
        asof_inputs["panels"],
        asof_inputs["equity_returns"].reindex(asof_inputs["calendar"]).fillna(0.0),
        asof_inputs["share_returns"].reindex(asof_inputs["calendar"]).fillna(0.0),
        asof_inputs["closes_full"],
        float(execution_scale),
        last,
        next_exec,
        activation,
        existing_positions,
        cold_start=cold_start,
        planned=planned,
    )
