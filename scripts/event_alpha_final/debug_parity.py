"""Deterministic first-divergence diagnostics for independent Event Alpha replay."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
import json
import math

import numpy as np
import pandas as pd

from event_v6.run import evaluate
from scripts.event_alpha.run_v5_alpha import _replay_long
from src.event_alpha.config import EQUITY_UNIVERSE, EventAlphaConfig
from src.event_alpha_final.account import combination_target
from src.event_alpha_final.ledger import connect_database
from src.event_alpha_final.pipeline import build_asof_inputs, generate_next_targets
from src.event_alpha_final.signals import generate_equity_events
from src.event_alpha_final.targets import equity_weights_for_session, plan_lots
from src.event_alpha_v7.benchmark import load_inputs
from src.event_alpha_v71.allocation import equal_risk_allocation
from src.event_alpha_v71.data import load_full_etf_history
from src.event_alpha_v81.inputs import load_research_inputs
from src.event_alpha_v8.etf import ORIGINAL_ETFS
from src.event_alpha_v9.run import build_specs, simulate

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs" / "event_alpha_final" / "parity_debug"
OUT.mkdir(parents=True, exist_ok=True)


@dataclass
class Difference:
    session: str
    stage: str
    instrument: str
    expected: object
    actual: object
    absolute_gap: float | None


def compare_scalar(session, stage, expected, actual, tolerance, instrument="PORTFOLIO"):
    if expected is None or actual is None:
        if expected is actual:
            return None
        return Difference(str(session), stage, instrument, expected, actual, None)
    expected = float(expected)
    actual = float(actual)
    if not (math.isfinite(expected) and math.isfinite(actual)):
        return Difference(str(session), stage, instrument, expected, actual, None)
    gap = abs(expected - actual)
    if gap <= tolerance:
        return None
    return Difference(str(session), stage, instrument, expected, actual, gap)


def compare_weights(session, stage, expected, actual, tolerance=1e-8):
    expected = pd.Series(expected, dtype=float)
    actual = pd.Series(actual, dtype=float)
    names = expected.index.union(actual.index)
    differences = []
    for ticker in names:
        left = float(expected.get(ticker, 0.0) or 0.0)
        right = float(actual.get(ticker, 0.0) or 0.0)
        diff = compare_scalar(session, stage, left, right, tolerance, str(ticker))
        if diff is not None:
            differences.append(diff)
    return differences


def compare_ids(session, stage, expected, actual):
    left = set(expected)
    right = set(actual)
    return {
        "session": str(session),
        "stage": stage,
        "missing": sorted(left - right),
        "unexpected": sorted(right - left),
        "matches": left == right,
    }


def save_differences(differences):
    frame = pd.DataFrame([asdict(item) for item in differences])
    frame.to_csv(OUT / "all_differences.csv", index=False)
    if not frame.empty:
        first = frame.groupby("stage", sort=False).head(1)
        first.to_csv(OUT / "first_difference_by_stage.csv", index=False)
        print(first.head(15).to_string(index=False))
    else:
        pd.DataFrame(columns=["session", "stage", "instrument", "expected", "actual", "absolute_gap"]).to_csv(
            OUT / "first_difference_by_stage.csv", index=False
        )
        print("NO_STAGE_DIFFERENCES")


def canonical_timing_bridge(book):
    daily = book["daily"].copy()
    bridge = pd.DataFrame(index=daily.index)
    bridge["pre_trade_nav"] = daily["nav_start"]
    bridge["post_trade_cash"] = daily["cash"]
    bridge["next_open_nav"] = daily["nav"]
    bridge["next_session"] = pd.Series(daily.index, index=daily.index).shift(-1)
    bridge["post_trade_nav"] = daily["nav_start"] - daily["cost_ret"] * daily["nav_start"]
    bridge["interval_interest"] = daily["interest_ret"] * daily["nav_start"]
    return bridge


def _window(calendar, n=252):
    return calendar[:-1][-n:]


def _event_id(sleeve, ticker, signal_date, entry_date):
    return f"{sleeve}|{ticker}|{pd.Timestamp(signal_date).date()}|{pd.Timestamp(entry_date).date()}"


def _active_ids(plans, calendar, session):
    session = pd.Timestamp(session)
    pos = {pd.Timestamp(day): i for i, day in enumerate(calendar)}
    if session not in pos:
        return []
    i = pos[session]
    active = []
    for lot in plans:
        if int(lot.entry_idx) <= i < int(lot.exit_idx):
            active.append(_event_id(lot.sleeve, lot.ticker, calendar[max(int(lot.entry_idx) - 1, 0)], calendar[int(lot.entry_idx)]))
    return active


def main():
    research = load_research_inputs(date_added=False)
    spec = build_specs(research)["V9_0"]
    canonical = simulate(research, spec, cash=True, haircut=0.005)
    bridge = canonical_timing_bridge(canonical)
    bridge.to_csv(OUT / "canonical_timing_bridge.csv")

    bundle = load_inputs()
    etf_opens, etf_closes = load_full_etf_history()
    generated = generate_equity_events(bundle, corrected=True)
    _, _, _, daily = evaluate(bundle["panels"], generated["events"])
    replay = _replay_long(generated["events"], bundle["panels"], EventAlphaConfig(), 0.08)
    precomputed = {
        "events": generated["events"],
        "equity_returns": daily,
        "scale": replay["replay"]["daily"]["scale"],
        "share_returns": research["share_returns"],
    }
    equity_opens = research["panels"]["open"][[c for c in research["panels"]["open"].columns if c in set(EQUITY_UNIVERSE)]]
    planned = plan_lots(generated["events"], equity_opens, research["calendar"])
    window = _window(research["calendar"], 252)
    start = window[0]

    research_ids = {
        _event_id(lot.sleeve, lot.ticker, research["calendar"][max(int(lot.entry_idx) - 1, 0)], research["calendar"][int(lot.entry_idx)])
        for lot in research["plans"]
    }
    forward_trades = planned[2]["trades"]
    forward_ids = set()
    if forward_trades is not None and not forward_trades.empty:
        for row in forward_trades.itertuples(index=False):
            forward_ids.add(_event_id(row.sleeve, row.ticker, row.signal_date, row.entry_date))

    differences = []
    scale_rows = []
    allocation_rows = []
    etf_rows = []
    session_rows = []
    funding_rows = []
    divergent_sessions = []

    # Target comparison uses the production as-of path. Canonical series are comparison only.
    for i, session in enumerate(window[:-1]):
        nxt = pd.Timestamp(window[i + 1])
        asof = build_asof_inputs(
            research["panels"],
            bundle["form4"],
            bundle["earn_raw"],
            etf_opens,
            etf_closes,
            session,
            precomputed=precomputed,
        )
        execution_scale = float(precomputed["scale"].loc[nxt])
        built = generate_next_targets(
            asof,
            nxt,
            pd.Timestamp("2016-01-01"),
            {},
            cold_start=False,
            planned=planned,
            execution_scale=execution_scale,
        )
        canon_eq = research["equity_weights"].loc[nxt].astype(float)
        fwd_eq = built["equity_weights"].reindex(canon_eq.index).fillna(0.0)
        # Research weights are already scaled. Compare scaled equity weights.
        eq_diffs = compare_weights(nxt.date(), "equity_scaled_weights", canon_eq, fwd_eq, 1e-8)
        canon_etf = research["etf_targets"].loc[nxt, ORIGINAL_ETFS].astype(float)
        fwd_etf = built["etf_targets"].reindex(ORIGINAL_ETFS).astype(float)
        etf_diffs = compare_weights(nxt.date(), "etf_raw_weights", canon_etf, fwd_etf, 1e-8)
        canon_alloc_eq = float(spec["allocation"].loc[nxt, "equity"])
        canon_alloc_def = float(spec["allocation"].loc[nxt, "defensive"])
        fwd_alloc_eq = float(built["allocation"]["equity"])
        fwd_alloc_def = float(built["allocation"]["defensive"])
        alloc_diffs = []
        for name, expected, actual in (
            ("equity", canon_alloc_eq, fwd_alloc_eq),
            ("defensive", canon_alloc_def, fwd_alloc_def),
        ):
            diff = compare_scalar(nxt.date(), "allocation", expected, actual, 1e-8, name)
            if diff is not None:
                alloc_diffs.append(diff)
        used_scale = float(asof["scale_series"].loc[nxt]) if nxt in asof["scale_series"].index else float(asof["scale"])
        canon_scale = float(research["scale"].loc[nxt])
        scale_diff = compare_scalar(nxt.date(), "equity_scale", canon_scale, used_scale, 1e-12)
        decision_scale = float(research["scale"].loc[pd.Timestamp(session)])
        scale_rows.append(
            {
                "decision_session": str(pd.Timestamp(session).date()),
                "execution_session": str(nxt.date()),
                "canonical_execution_scale": canon_scale,
                "forward_used_scale": used_scale,
                "canonical_decision_scale": decision_scale,
                "gap_vs_execution": abs(canon_scale - used_scale),
                "gap_vs_decision": abs(canon_scale - decision_scale),
            }
        )
        allocation_rows.append(
            {
                "execution_session": str(nxt.date()),
                "canonical_equity": canon_alloc_eq,
                "forward_equity": fwd_alloc_eq,
                "canonical_defensive": canon_alloc_def,
                "forward_defensive": fwd_alloc_def,
                "equity_gap": abs(canon_alloc_eq - fwd_alloc_eq),
                "defensive_gap": abs(canon_alloc_def - fwd_alloc_def),
            }
        )
        etf_gap = float((canon_etf - fwd_etf).abs().max())
        etf_rows.append(
            {
                "decision_session": str(pd.Timestamp(session).date()),
                "execution_session": str(nxt.date()),
                "max_gap": etf_gap,
                "canonical": json.dumps({k: float(canon_etf[k]) for k in ORIGINAL_ETFS}),
                "forward": json.dumps({k: float(fwd_etf[k]) for k in ORIGINAL_ETFS}),
            }
        )
        names = list(research["equity_weights"].columns) + list(ORIGINAL_ETFS)
        canon_target = combination_target(
            canon_eq.reindex(research["equity_weights"].columns).fillna(0.0).to_numpy(),
            canon_etf.reindex(ORIGINAL_ETFS).fillna(0.0).to_numpy(),
            canon_alloc_eq,
            canon_alloc_def,
        )
        fwd_target = pd.Series({name: float(built["targets"].get(name, 0.0)) for name in names})
        target_diffs = compare_weights(nxt.date(), "combined_targets", pd.Series(canon_target, index=names), fwd_target, 1e-8)
        stage_diffs = []
        if scale_diff is not None:
            stage_diffs.append(scale_diff)
        stage_diffs.extend(eq_diffs[:3])
        stage_diffs.extend(etf_diffs)
        stage_diffs.extend(alloc_diffs)
        stage_diffs.extend(target_diffs[:3])
        if stage_diffs and len(divergent_sessions) < 5:
            divergent_sessions.append(str(nxt.date()))
            differences.extend(stage_diffs)
        session_rows.append(
            {
                "decision_session": str(pd.Timestamp(session).date()),
                "execution_session": str(nxt.date()),
                "equity_scale": used_scale,
                "equity_allocation": fwd_alloc_eq,
                "defensive_allocation": fwd_alloc_def,
                "equity_weight_gap": float((canon_eq - fwd_eq).abs().max()) if len(canon_eq) else 0.0,
                "etf_weight_gap": etf_gap,
                "allocation_gap": max(abs(canon_alloc_eq - fwd_alloc_eq), abs(canon_alloc_def - fwd_alloc_def)),
                "target_gap": float((pd.Series(canon_target, index=names) - fwd_target).abs().max()),
                "scale_gap": abs(canon_scale - used_scale),
            }
        )

    # Funding reconciliation on research plans versus independently planned lots.
    research_plans = []
    for lot in research["plans"]:
        entry = research["calendar"][int(lot.entry_idx)]
        exit_session = research["calendar"][int(lot.exit_idx)] if int(lot.exit_idx) < len(research["calendar"]) else pd.NaT
        signal = research["calendar"][max(int(lot.entry_idx) - 1, 0)]
        research_plans.append(
            {
                "event_id": str(lot.trade_id),
                "ticker": lot.ticker,
                "sleeve": lot.sleeve,
                "signal_date": signal,
                "eligible_date": entry,
                "canonical_funded": True,
                "canonical_entry_date": entry,
                "canonical_exit_date": exit_session,
                "canonical_weight": float(lot.base_weight),
            }
        )
    forward_plans = []
    if forward_trades is not None and not forward_trades.empty:
        for row in forward_trades.itertuples(index=False):
            forward_plans.append(
                {
                    "event_id": str(row.trade_id),
                    "ticker": str(row.ticker),
                    "sleeve": str(row.sleeve),
                    "signal_date": pd.Timestamp(row.signal_date),
                    "eligible_date": pd.Timestamp(row.entry_date),
                    "forward_funded": True,
                    "forward_entry_date": pd.Timestamp(row.entry_date),
                    "forward_exit_date": pd.Timestamp(row.exit_date) if pd.notna(row.exit_date) else pd.NaT,
                    "forward_weight": float(row.weight),
                }
            )
    left = pd.DataFrame(research_plans)
    right = pd.DataFrame(forward_plans)
    keys = ["ticker", "sleeve", "signal_date", "eligible_date"]
    for frame in (left, right):
        for column in ("signal_date", "eligible_date"):
            frame[column] = pd.to_datetime(frame[column]).dt.normalize()
    funding = left.merge(right, on=keys, how="outer", suffixes=("_canonical", "_forward"), indicator=True)
    funding["canonical_funded"] = funding["canonical_funded"].eq(True)
    funding["forward_funded"] = funding["forward_funded"].eq(True)
    funding.to_csv(OUT / "funding_diff.csv", index=False)

    pd.DataFrame(scale_rows).to_csv(OUT / "equity_scale_diff.csv", index=False)
    pd.DataFrame(allocation_rows).to_csv(OUT / "allocation_diff.csv", index=False)
    pd.DataFrame(etf_rows).to_csv(OUT / "etf_target_diff.csv", index=False)
    pd.DataFrame(session_rows).to_csv(OUT / "session_stage_gaps.csv", index=False)

    # Independent allocation check: causal history only, no copied future return.
    causal_rows = []
    equity_returns = research["equity_returns"].astype(float)
    defensive_returns = research["share_returns"].astype(float)
    for i, session in enumerate(window[:-1]):
        nxt = pd.Timestamp(window[i + 1])
        hist_eq = equity_returns.loc[: pd.Timestamp(session)]
        hist_def = defensive_returns.loc[: pd.Timestamp(session)]
        extended_eq = pd.concat([hist_eq, pd.Series({nxt: float(hist_eq.iloc[-1])})]).sort_index()
        extended_def = pd.concat([hist_def, pd.Series({nxt: float(hist_def.iloc[-1])})]).sort_index()
        alloc, _, _ = equal_risk_allocation(extended_eq, extended_def, lookback=63, min_periods=20, target_vol=0.08, extra_lag=1)
        causal_rows.append(
            {
                "execution_session": str(nxt.date()),
                "canonical_equity": float(spec["allocation"].loc[nxt, "equity"]),
                "asof_appended_equity": float(alloc.loc[nxt, "equity"]),
                "gap": abs(float(spec["allocation"].loc[nxt, "equity"]) - float(alloc.loc[nxt, "equity"])),
            }
        )
    pd.DataFrame(causal_rows).to_csv(OUT / "allocation_asof_check.csv", index=False)

    save_differences(differences)
    gaps = pd.DataFrame(session_rows)
    first = {}
    for column, stage in (
        ("scale_gap", "equity_scale"),
        ("equity_weight_gap", "equity_scaled_weights"),
        ("etf_weight_gap", "etf_raw_weights"),
        ("allocation_gap", "allocation"),
        ("target_gap", "combined_targets"),
    ):
        hit = gaps.loc[gaps[column] > (1e-12 if column == "scale_gap" else 1e-8)]
        first[stage] = None if hit.empty else hit.iloc[0][["execution_session", column]].to_dict()
    summary = {
        "window_start": str(pd.Timestamp(start).date()),
        "first_execution": str(pd.Timestamp(window[1]).date()),
        "generated_events": len(generated["events"]),
        "research_events": len(research["events"]),
        "research_funded": int(len(research_ids)),
        "forward_funded": int(len(forward_ids)),
        "funded_id_mismatch": int(len(research_ids.symmetric_difference(forward_ids))),
        "funding_outer_mismatch": int((~funding["canonical_funded"]) .sum() + (~funding["forward_funded"]).sum()) if not funding.empty else 0,
        "first_stage_gaps": first,
        "max_target_gap": float(gaps["target_gap"].max()),
        "max_etf_gap": float(gaps["etf_weight_gap"].max()),
        "max_allocation_gap": float(gaps["allocation_gap"].max()),
        "max_equity_weight_gap": float(gaps["equity_weight_gap"].max()),
        "max_scale_gap": float(gaps["scale_gap"].max()),
        "max_asof_allocation_gap": float(pd.DataFrame(causal_rows)["gap"].max()),
        "divergent_sessions_logged": divergent_sessions,
        "start_cash": float(canonical["daily"].loc[start, "cash"]),
        "start_nav_start": float(canonical["daily"].loc[start, "nav_start"]),
        "start_post_trade_cash": float(bridge.loc[start, "post_trade_cash"]),
        "start_next_open_nav": float(bridge.loc[start, "next_open_nav"]),
    }
    (OUT / "first_difference_report.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
