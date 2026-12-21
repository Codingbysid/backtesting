"""Funded-event attribution for combined portfolios."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha_v71.attribution import trade_attribution


def attribute_equity_events(
    plans,
    calendar,
    opens: pd.DataFrame,
    scale: pd.Series,
    allocation_equity: pd.Series,
    nav: pd.Series,
    cost_bps: float = 15.0,
) -> pd.DataFrame:
    """Attribute combined-book P&L to equity events using applied weights.

    Applied weight on session t is base_weight * equity_scale[t] * allocation_equity[t].
    Fees are charged on attributed weight changes, not on a second physical pass.
    """
    calendar = pd.DatetimeIndex(calendar)
    n = len(calendar)
    rate = cost_bps / 10_000.0
    rows = []
    for lot in plans:
        entry = int(lot.entry_idx)
        exit_i = min(int(lot.exit_idx), n - 1)
        if entry >= n - 1 or exit_i <= entry:
            continue
        weights = []
        gross = 0.0
        fees = 0.0
        capital_days = 0.0
        prev_w = 0.0
        entry_nav = float(nav.iloc[entry])
        initial_notional = 0.0
        for i in range(entry, exit_i):
            w = float(lot.base_weight) * float(scale.iloc[i]) * float(allocation_equity.iloc[i])
            weights.append(w)
            px0 = float(opens.iloc[i][lot.ticker])
            px1 = float(opens.iloc[i + 1][lot.ticker]) if i < n - 1 else px0
            if not (np.isfinite(px0) and px0 > 0 and np.isfinite(px1) and px1 > 0):
                raise ValueError(f"Missing price for attributed event {lot.trade_id}")
            start_nav = float(nav.iloc[i])
            if i == entry:
                initial_notional = w * start_nav
            fee = abs(w - prev_w) * rate * start_nav
            fees += fee
            gross += w * (px1 / px0 - 1.0) * start_nav
            capital_days += w * start_nav
            prev_w = w
        exit_nav = float(nav.iloc[min(exit_i, n - 1)])
        exit_fee = abs(prev_w) * rate * exit_nav
        fees += exit_fee
        net = gross - fees
        avg_capital = capital_days / max(len(weights), 1)
        rows.append(
            {
                "event_id": str(lot.trade_id),
                "ticker": lot.ticker,
                "sleeve": lot.sleeve,
                "execution_date": calendar[entry],
                "exit_date": calendar[min(exit_i, n - 1)],
                "initial_notional": float(initial_notional),
                "entry_nav": entry_nav,
                "gross_pnl": float(gross),
                "fees": float(fees),
                "net_pnl": float(net),
                "capital_days": float(capital_days),
                "applied_notional": float(initial_notional),
                "asset_type": "equity",
                "is_new_event": True,
                "return_on_initial": float(net / initial_notional) if initial_notional > 0 else np.nan,
                "return_on_average": float(net / avg_capital) if avg_capital > 0 else np.nan,
            }
        )
    return pd.DataFrame(rows)


def event_expectancy(ledger: pd.DataFrame):
    funded = ledger.loc[ledger["applied_notional"] > 1e-8].copy()
    if funded.empty:
        return None, {"status": "UNAVAILABLE"}
    stats = trade_attribution(funded)
    return stats["expectancy_bps"] / 10_000.0, stats


def reconcile_attribution(equity_pnl, etf_pnl, interest, nav_change, tol=1.0):
    explained = float(equity_pnl) + float(etf_pnl) + float(interest)
    gap = float(nav_change) - explained
    return {
        "equity_pnl": float(equity_pnl),
        "etf_pnl": float(etf_pnl),
        "interest": float(interest),
        "explained": explained,
        "nav_change": float(nav_change),
        "gap": gap,
        "reconciled": abs(gap) <= tol,
    }
