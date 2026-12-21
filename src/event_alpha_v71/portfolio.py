"""Combined physical-account simulation. Not a production module."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha_v71.accounting import LongOnlyAccount
from src.event_alpha_v71.cash import cash_interest_amount
from src.event_alpha_v71.config import START_NAV


def applied_equity_weights(bundle, opens: pd.DataFrame) -> pd.DataFrame:
    """Reconstruct V7 control-mode applied weights from funded plans and the replay scale."""
    calendar = opens.index
    scale = bundle["replay"]["daily"]["scale"].reindex(calendar)
    weights = pd.DataFrame(0.0, index=calendar, columns=opens.columns)
    n = len(calendar)
    for lot in bundle["plans"]:
        last = min(lot.exit_idx, n - 1)
        for i in range(lot.entry_idx, last):
            weights.iat[i, weights.columns.get_loc(lot.ticker)] += float(lot.base_weight) * float(scale.iloc[i])
    return weights


def sleeve_target_frame(eval_calendar, equity_weights: pd.DataFrame, etf_weights: pd.DataFrame) -> pd.DataFrame:
    eq = equity_weights.reindex(eval_calendar).fillna(0.0)
    et = etf_weights.reindex(eval_calendar).fillna(0.0)
    overlap = eq.columns.intersection(et.columns)
    if len(overlap):
        raise ValueError(f"Sleeve instruments overlap: {list(overlap)}")
    return pd.concat([eq, et], axis=1)


def simulate_combined_account(
    opens: pd.DataFrame,
    equity_weights: pd.DataFrame,
    etf_targets: pd.DataFrame,
    allocation: pd.DataFrame,
    cost_bps: dict[str, float],
    cash_rate: pd.Series | None = None,
    delay_bars: int = 0,
) -> dict:
    calendar = opens.index
    tickers = list(equity_weights.columns) + list(etf_targets.columns)
    account = LongOnlyAccount(tickers, initial_nav=START_NAV, cost_bps=cost_bps)
    eq = equity_weights.reindex(calendar).fillna(0.0)
    et = etf_targets.reindex(calendar).fillna(0.0)
    alloc = allocation.reindex(calendar).fillna(0.0)
    if delay_bars:
        eq = eq.shift(delay_bars).fillna(0.0)
        et = et.shift(delay_bars).fillna(0.0)
        alloc = alloc.shift(delay_bars).fillna(0.0)
    rows = []
    prev_target = pd.Series(0.0, index=tickers)
    interest_total = 0.0
    fee_total = 0.0
    n = len(calendar)
    for i, dt in enumerate(calendar):
        prices = opens.loc[dt, tickers]
        nav_start = float(account.cash) if i == 0 else account.nav(prices)
        target = pd.concat(
            [
                eq.loc[dt] * float(alloc.loc[dt, "equity"]),
                et.loc[dt] * float(alloc.loc[dt, "defensive"]),
            ]
        ).reindex(tickers).fillna(0.0)
        if float(target.sum()) > 1.0 + 1e-10:
            target = target / float(target.sum())
        traded = False
        fees = 0.0
        if float((target - prev_target).abs().sum()) > 1e-12 or i == 0:
            result = account.rebalance(dt, prices, target, reason="allocation")
            fees = float(result["fees"])
            fee_total += fees
            traded = True
            prev_target = target
        interest = 0.0
        if i < n - 1:
            if cash_rate is not None:
                days = int((pd.Timestamp(calendar[i + 1]) - pd.Timestamp(dt)).days)
                interest = cash_interest_amount(max(account.cash, 0.0), float(cash_rate.loc[dt]), days)
                account.credit_cash(interest)
                interest_total += interest
            nav_end = account.nav(opens.loc[calendar[i + 1], tickers])
        else:
            result = account.liquidate(dt, prices)
            fees += float(result["fees"])
            fee_total += float(result["fees"])
            nav_end = float(account.cash)
        net = nav_end / nav_start - 1.0
        weights = account.weights(prices) if i < n - 1 else pd.Series(0.0, index=tickers)
        eq_cols = list(equity_weights.columns)
        et_cols = list(etf_targets.columns)
        rows.append(
            {
                "date": dt,
                "net_ret": net,
                "gross_ret": net + fees / nav_start - interest / nav_start,
                "cost_ret": fees / nav_start,
                "interest_ret": interest / nav_start,
                "cash": float(account.cash),
                "cash_weight": float(account.cash / nav_end) if nav_end else 1.0,
                "gross_exposure": float(weights.abs().sum()),
                "equity_exposure": float(weights.reindex(eq_cols).clip(lower=0).sum()),
                "etf_exposure": float(weights.reindex(et_cols).clip(lower=0).sum()),
                "equity_weight": float(alloc.loc[dt, "equity"]),
                "etf_weight": float(alloc.loc[dt, "defensive"]),
                "forecast_note": float(alloc.loc[dt].sum()),
                "traded": traded,
                "nav": nav_end,
                "active_equity": int((weights.reindex(eq_cols) > 1e-12).sum()),
                "active_etf": int((weights.reindex(et_cols) > 1e-12).sum()),
            }
        )
    daily = pd.DataFrame(rows).set_index("date")
    daily["cum_cost"] = daily["cost_ret"].cumsum()
    return {
        "daily": daily,
        "trades": pd.DataFrame(account.trades),
        "fees": fee_total,
        "interest": interest_total,
        "ending_cash": account.cash,
    }
