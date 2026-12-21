"""Portfolio runners for V10_0..V10_13 reusing verified V9 baseline & physical accounting."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from scripts.event_alpha.run_v5_alpha import _replay_long
from src.event_alpha.config import EventAlphaConfig
from src.event_alpha.signals import EventCandidate
from src.event_alpha_v72.portfolio import applied_equity_weights
from src.event_alpha_v81.inputs import load_research_inputs
from src.event_alpha_v9.run import build_specs as build_v9_specs
from src.event_alpha_v9.run import simulate as simulate_v9
from src.event_alpha_v10.accounting import combine_sleeve_targets, run_physical_combined
from src.event_alpha_v10.config import V10_BOOKS, V10Config


def build_sleeve_equity_weights(
    events: list[EventCandidate],
    panels: dict[str, pd.DataFrame],
    calendar: pd.DatetimeIndex,
    target_vol: float = 0.08,
) -> tuple[pd.DataFrame, pd.Series, list, pd.DataFrame]:
    """Simulate a standalone equity event sleeve with exact V7/V9 8% vol-target & caps."""
    if not events:
        return pd.DataFrame(index=calendar), pd.Series(0.0, index=calendar), [], pd.DataFrame()
    ea_cfg = EventAlphaConfig()
    replay = _replay_long(events, panels, ea_cfg, target_vol)
    weights = applied_equity_weights(replay, panels["open"]).reindex(calendar).fillna(0.0)
    used = [c for c in weights.columns if float(weights[c].abs().sum()) > 1e-12]
    weights = weights[used]
    daily_net = replay["replay"]["daily"]["net_ret"].reindex(calendar).fillna(0.0)
    plans = replay["plans"]
    trades = replay["control"]["trades"] if "control" in replay else pd.DataFrame()
    return weights, daily_net, plans, trades


def run_all_v10_books(
    v9_inputs: dict,
    fund_events: dict[str, list[EventCandidate]],
    cfg: V10Config,
    cost_multiplier: float = 1.0,
    delay_bars: int = 0,
    cash: bool = True,
    haircut: float = 0.005,
    only_books: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Run V10_0..V10_13 under identical physical share accounting and stress settings."""
    calendar = v9_inputs["calendar"]
    panels = v9_inputs["panels"]
    v9_specs = build_v9_specs(v9_inputs)

    # Precompute standalone fundamental sleeve weights & unscaled vol-targeted returns
    fund_w: dict[str, pd.DataFrame] = {}
    fund_r: dict[str, pd.Series] = {}
    fund_plans: dict[str, list] = {}
    fund_trades: dict[str, pd.DataFrame] = {}
    for sl in ("S10", "S11", "S12"):
        evs = fund_events.get(sl, [])
        w, r, pl, tr = build_sleeve_equity_weights(evs, panels, calendar, target_vol=cfg.target_vol)
        fund_w[sl] = w
        fund_r[sl] = r
        fund_plans[sl] = pl
        fund_trades[sl] = tr

    # Base books (V9_0, V9_1, V9_2) for exact reference & combination
    base_results: dict[str, dict] = {}
    for b_name in ("V9_0", "V9_1", "V9_2"):
        base_results[b_name] = simulate_v9(
            v9_inputs,
            v9_specs[b_name],
            multiplier=cost_multiplier,
            delay=delay_bars,
            cash=cash,
            haircut=haircut,
        )

    results: dict[str, dict[str, Any]] = {}
    for book_id, spec in V10_BOOKS.items():
        if only_books is not None and book_id not in only_books:
            continue
        kind = spec["kind"]
        if kind == "v9_ref":
            v9_name = spec["v9_name"]
            res = base_results[v9_name]
            results[book_id] = {
                "book": res,
                "spec": spec,
                "eq_weights": v9_inputs["equity_weights"],
                "etf_targets": v9_inputs["etf_targets"] if v9_name != "V9_1" else pd.DataFrame(0.0, index=calendar, columns=v9_inputs["etf_names"]),
                "allocation": v9_specs[v9_name]["allocation"],
                "base_plans": v9_inputs["plans"],
                "fund_plans": {},
                "scale": pd.Series(1.0, index=calendar),
                "is_empty": False,
            }
        elif kind == "standalone":
            sl = spec["sleeve"]
            w_sl = fund_w[sl]
            zero_etf = pd.DataFrame(0.0, index=calendar, columns=v9_inputs["etf_names"])
            alloc_unit = pd.DataFrame({"equity": 1.0, "defensive": 0.0}, index=calendar)
            if w_sl.empty:
                # Empty sleeve stays 100% in physical cash (never fabricated!)
                res = run_physical_combined(
                    pd.DataFrame(index=calendar),
                    zero_etf,
                    alloc_unit,
                    v9_inputs,
                    cost_multiplier=cost_multiplier,
                    delay_bars=delay_bars,
                    cash=cash,
                    haircut=haircut,
                )
                results[book_id] = {
                    "book": res,
                    "spec": spec,
                    "eq_weights": w_sl,
                    "etf_targets": zero_etf,
                    "allocation": alloc_unit,
                    "base_plans": [],
                    "fund_plans": {sl: []},
                    "scale": pd.Series(1.0, index=calendar),
                    "is_empty": True,
                }
            else:
                res = run_physical_combined(
                    w_sl,
                    zero_etf,
                    alloc_unit,
                    v9_inputs,
                    cost_multiplier=cost_multiplier,
                    delay_bars=delay_bars,
                    cash=cash,
                    haircut=haircut,
                )
                results[book_id] = {
                    "book": res,
                    "spec": spec,
                    "eq_weights": w_sl,
                    "etf_targets": zero_etf,
                    "allocation": alloc_unit,
                    "base_plans": [],
                    "fund_plans": {sl: fund_plans[sl]},
                    "scale": pd.Series(1.0, index=calendar),
                    "is_empty": False,
                }
        elif kind == "combo":
            base_name = spec["base"]
            base_w = float(spec["base_w"])
            f_budgets = dict(spec["fund_w"])
            comp_rets = {"base": base_results[base_name]["daily"]["net_ret"], **fund_r}
            eq_agg, etf_agg, unit_alloc, sc = combine_sleeve_targets(
                base_eq_weights=v9_inputs["equity_weights"],
                base_etf_targets=v9_inputs["etf_targets"],
                base_alloc=v9_specs[base_name]["allocation"],
                base_budget=base_w,
                fund_eq_weights={k: fund_w[k] for k in f_budgets},
                fund_budgets=f_budgets,
                component_returns=comp_rets,
                calendar=calendar,
                target_vol=cfg.target_vol,
                max_gross=cfg.max_gross,
                max_pos=cfg.max_pos,
                max_sector=cfg.max_sector,
            )
            res = run_physical_combined(
                eq_agg,
                etf_agg,
                unit_alloc,
                v9_inputs,
                cost_multiplier=cost_multiplier,
                delay_bars=delay_bars,
                cash=cash,
                haircut=haircut,
            )
            results[book_id] = {
                "book": res,
                "spec": spec,
                "eq_weights": eq_agg,
                "etf_targets": etf_agg,
                "allocation": unit_alloc,
                "base_plans": v9_inputs["plans"],
                "fund_plans": {k: fund_plans[k] for k in f_budgets},
                "scale": sc,
                "is_empty": False,
            }
        else:
            raise ValueError(f"Unknown book kind: {kind}")

    return results


def load_v9_baseline_inputs(date_added: bool = False) -> dict:
    return load_research_inputs(date_added=date_added)
