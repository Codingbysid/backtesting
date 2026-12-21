"""Physical-account combination engine for V10 (zero double-counted fees, zero leverage)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha.config import TICKER_TO_SECTOR
from src.event_alpha_v81.account import simulate_physical_book
from src.event_alpha_v81.inputs import combined_opens, cost_map


def combine_sleeve_targets(
    base_eq_weights: pd.DataFrame,
    base_etf_targets: pd.DataFrame,
    base_alloc: pd.DataFrame,
    base_budget: float,
    fund_eq_weights: dict[str, pd.DataFrame],
    fund_budgets: dict[str, float],
    component_returns: dict[str, pd.Series],
    calendar: pd.DatetimeIndex,
    target_vol: float = 0.08,
    max_gross: float = 1.0,
    max_pos: float = 0.10,
    max_sector: float = 0.30,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.Series]:
    """Combine base book (V9_0 or V9_2) with fundamental sleeve budgets into ONE target matrix.

    Causal risk control:
      - Computes 63-session rolling vol of the unscaled budget mix shifted by 2 sessions
        (matches V9 `extra_lag=1`: uses only completed returns strictly before execution open).
      - Applies uniform scale `min(1.0, target_vol / forecast_vol)` across sleeves (never levers up).
      - Unused budget of an empty/insufficient-coverage sleeve stays in physical cash (never redistributed).
      - Enforces per-name <= 10%, per-sector <= 30%, and total gross <= 100% every bar.
    """
    all_eq_cols = sorted(
        set(base_eq_weights.columns)
        | set().union(*[set(df.columns) for df in fund_eq_weights.values()])
    )
    etf_cols = list(base_etf_targets.columns)

    # Budget-weighted unscaled return series (missing/empty sleeves contribute 0.0 -> cash)
    mix_ret = pd.Series(0.0, index=calendar, dtype=float)
    if base_budget > 0 and "base" in component_returns:
        mix_ret = mix_ret + base_budget * component_returns["base"].reindex(calendar).fillna(0.0)
    for sl_name, w_b in fund_budgets.items():
        if w_b > 0 and sl_name in component_returns:
            mix_ret = mix_ret + w_b * component_returns[sl_name].reindex(calendar).fillna(0.0)

    forecast_vol = mix_ret.shift(2).rolling(63, min_periods=20).std(ddof=1) * np.sqrt(252.0)
    scale = (target_vol / forecast_vol.replace(0.0, np.nan)).clip(lower=0.0, upper=1.0).fillna(1.0)

    # Aggregate raw equity weights across base + fundamental sleeves
    b_eq_alloc = base_alloc["equity"].reindex(calendar).fillna(0.0) if "equity" in base_alloc.columns else pd.Series(0.0, index=calendar)
    b_et_alloc = base_alloc["defensive"].reindex(calendar).fillna(0.0) if "defensive" in base_alloc.columns else pd.Series(0.0, index=calendar)

    eq_agg = pd.DataFrame(0.0, index=calendar, columns=all_eq_cols)
    if base_budget > 0 and not base_eq_weights.empty:
        aligned_b = base_eq_weights.reindex(index=calendar, columns=all_eq_cols, fill_value=0.0)
        eq_agg = eq_agg.add(aligned_b.mul(base_budget * b_eq_alloc, axis=0), fill_value=0.0)

    for sl_name, w_b in fund_budgets.items():
        df_f = fund_eq_weights.get(sl_name)
        if w_b > 0 and df_f is not None and not df_f.empty:
            aligned_f = df_f.reindex(index=calendar, columns=all_eq_cols, fill_value=0.0)
            eq_agg = eq_agg.add(aligned_f.mul(w_b, axis=0), fill_value=0.0)

    etf_agg = pd.DataFrame(0.0, index=calendar, columns=etf_cols)
    if base_budget > 0 and not base_etf_targets.empty:
        etf_agg = base_etf_targets.reindex(index=calendar, columns=etf_cols, fill_value=0.0).mul(base_budget * b_et_alloc, axis=0)

    # Apply aggregate causal volatility target
    eq_agg = eq_agg.mul(scale, axis=0)
    etf_agg = etf_agg.mul(scale, axis=0)

    # Enforce per-position (<= 10%), per-sector (<= 30%), and gross (<= 100%) caps per bar
    if all_eq_cols:
        eq_agg = eq_agg.clip(lower=0.0, upper=max_pos)
        sector_groups: dict[str, list[str]] = {}
        for tk in all_eq_cols:
            sector_groups.setdefault(TICKER_TO_SECTOR.get(tk, "Unknown"), []).append(tk)
        for sec, cols in sector_groups.items():
            sec_sum = eq_agg[cols].sum(axis=1)
            over = sec_sum > max_sector + 1e-12
            if over.any():
                factor = max_sector / sec_sum.loc[over]
                eq_agg.loc[over, cols] = eq_agg.loc[over, cols].mul(factor, axis=0)

    total_gross = eq_agg.sum(axis=1) + etf_agg.sum(axis=1)
    over_g = total_gross > max_gross + 1e-12
    if over_g.any():
        factor = max_gross / total_gross.loc[over_g]
        if all_eq_cols:
            eq_agg.loc[over_g] = eq_agg.loc[over_g].mul(factor, axis=0)
        if etf_cols:
            etf_agg.loc[over_g] = etf_agg.loc[over_g].mul(factor, axis=0)

    # Drop all-zero equity columns for faster FastAccount execution
    used_eq = [c for c in eq_agg.columns if float(eq_agg[c].abs().sum()) > 1e-12]
    eq_agg = eq_agg[used_eq]
    # Unit allocation frame since budget & vol scaling are already baked into targets
    unit_alloc = pd.DataFrame({"equity": 1.0, "defensive": 1.0}, index=calendar)
    return eq_agg, etf_agg, unit_alloc, scale


def run_physical_combined(
    eq_weights: pd.DataFrame,
    etf_targets: pd.DataFrame,
    allocation: pd.DataFrame,
    v9_inputs: dict,
    cost_multiplier: float = 1.0,
    delay_bars: int = 0,
    cash: bool = True,
    haircut: float = 0.005,
) -> dict:
    """Execute aggregated target weights through the verified V8.1 physical share account."""
    calendar = v9_inputs["calendar"]
    eq_names = list(eq_weights.columns)
    etf_names = list(etf_targets.columns)
    opens = combined_opens(v9_inputs["panels"], eq_names, v9_inputs["opens_full"], etf_names, calendar)
    costs = cost_map(eq_names, etf_names, cost_multiplier)
    return simulate_physical_book(
        opens=opens,
        equity_weights=eq_weights,
        etf_targets=etf_targets,
        allocation=allocation,
        cost_bps=costs,
        cash_rate=v9_inputs["known_rates"] if cash else None,
        haircut=haircut,
        delay_bars=delay_bars,
        mode="combination",
    )
