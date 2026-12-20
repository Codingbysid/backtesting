"""Sector-residual overlay: long the event name, short the matching sector ETF."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha.config import SECTOR_TO_ETF, EventAlphaConfig
from src.event_alpha.risk import LotPlan

ETF_ONE_WAY = 0.0005
ETF_BORROW_ANNUAL = 0.0050


def replay_sector_residual(
    plans: list[LotPlan],
    opens: pd.DataFrame,
    cfg: EventAlphaConfig,
    vol_target: float | None = 0.08,
    cost_multiplier: float = 1.0,
) -> dict:
    """
    Each funded lot is held dollar-neutral against its sector ETF.
    Combined long + short gross is capped at cfg.max_gross_exposure.
    """
    dates = list(opens.index)
    n = len(dates)
    stock_cost = cost_multiplier * cfg.one_way_cost_bps / 10_000.0
    etf_cost = cost_multiplier * ETF_ONE_WAY
    by_entry: dict[int, list[LotPlan]] = {}
    for lot in plans:
        by_entry.setdefault(lot.entry_idx, []).append(lot)

    active: dict[str, LotPlan] = {}
    long_w: dict[str, float] = {}
    short_w: dict[str, float] = {}
    applied_long: dict[str, float] = {}
    applied_short: dict[str, float] = {}
    unscaled_hist: list[float] = []
    rows = []
    prev_scale = 1.0

    def _etf(lot: LotPlan) -> str | None:
        etf = SECTOR_TO_ETF.get(lot.sector)
        if etf and etf in opens.columns:
            return etf
        return None

    for i, dt in enumerate(dates):
        exiting = [tid for tid, lot in active.items() if i >= lot.exit_idx or i == n - 1]
        exit_cost = 0.0
        for tid in exiting:
            exit_cost += applied_long.get(tid, 0.0) * stock_cost
            exit_cost += applied_short.get(tid, 0.0) * etf_cost
            active.pop(tid, None)
            long_w.pop(tid, None)
            short_w.pop(tid, None)
            applied_long.pop(tid, None)
            applied_short.pop(tid, None)

        entered = 0
        if i < n - 1:
            for lot in by_entry.get(i, []):
                etf = _etf(lot)
                if etf is None:
                    continue
                # Half the original long weight on each side keeps combined gross near the long-only book.
                desired_long = 0.5 * min(cfg.max_position_weight, lot.base_weight)
                desired_short = desired_long
                name_used = sum(v for t, v in long_w.items() if active[t].ticker == lot.ticker)
                sector_used = sum(v for t, v in long_w.items() if active[t].sector == lot.sector)
                gross_used = sum(long_w.values()) + sum(short_w.values())
                room = min(
                    0.5 * cfg.max_position_weight - name_used,
                    0.5 * cfg.max_sector_exposure - sector_used,
                    0.5 * (cfg.max_gross_exposure - gross_used),
                    desired_long,
                )
                weight = max(0.0, room)
                if weight <= 1e-6:
                    continue
                active[lot.trade_id] = lot
                long_w[lot.trade_id] = weight
                short_w[lot.trade_id] = weight
                entered += 1

        forecast = 0.0
        if len(unscaled_hist) >= 8:
            window = np.asarray(unscaled_hist[-20:], dtype=float)
            forecast = float(np.std(window, ddof=1) * np.sqrt(252.0)) if len(window) > 1 else 0.0
        scale = 1.0
        if vol_target is not None and forecast > 1e-8:
            scale = min(1.0, vol_target / forecast)

        resize_cost = 0.0
        for tid in list(long_w):
            tgt_l = long_w[tid] * scale
            tgt_s = short_w[tid] * scale
            resize_cost += abs(tgt_l - applied_long.get(tid, 0.0)) * stock_cost
            resize_cost += abs(tgt_s - applied_short.get(tid, 0.0)) * etf_cost
            applied_long[tid] = tgt_l
            applied_short[tid] = tgt_s

        gross_bar = 0.0
        raw_bar = 0.0
        short_carry = 0.0
        if i < n - 1:
            for tid, lot in active.items():
                etf = _etf(lot)
                s0 = float(opens.at[dates[i], lot.ticker])
                s1 = float(opens.at[dates[i + 1], lot.ticker])
                e0 = float(opens.at[dates[i], etf]) if etf else np.nan
                e1 = float(opens.at[dates[i + 1], etf]) if etf else np.nan
                sr = (s1 / s0 - 1.0) if np.isfinite(s0) and s0 > 0 and np.isfinite(s1) and s1 > 0 else 0.0
                er = (e1 / e0 - 1.0) if np.isfinite(e0) and e0 > 0 and np.isfinite(e1) and e1 > 0 else 0.0
                raw_bar += long_w[tid] * sr - short_w[tid] * er
                gross_bar += applied_long[tid] * sr - applied_short[tid] * er
                short_carry += applied_short[tid] * ETF_BORROW_ANNUAL / 252.0

        long_gross = sum(applied_long.values())
        short_gross = sum(applied_short.values())
        cost_bar = exit_cost + resize_cost + short_carry
        rows.append(
            {
                "date": dt,
                "gross_ret": gross_bar,
                "cost_ret": cost_bar,
                "net_ret": gross_bar - cost_bar,
                "gross_exposure": long_gross + short_gross,
                "long_exposure": long_gross,
                "hedge_weight": -short_gross,
                "scale": scale,
                "new_entries": entered,
            }
        )
        unscaled_hist.append(raw_bar)
        prev_scale = scale

    daily = pd.DataFrame(rows).set_index("date")
    return {"daily": daily, "funded": int(daily["new_entries"].sum())}
