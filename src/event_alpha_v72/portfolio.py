"""V7.2 combined account. Cash accrual uses ACT/365-366."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha_v71.accounting import LongOnlyAccount
from src.event_alpha_v71.portfolio import applied_equity_weights
from src.event_alpha_v72.cash import cash_interest_amount
from src.event_alpha_v72.config import START_NAV


def simulate_combined_account(
    opens: pd.DataFrame,
    equity_weights: pd.DataFrame,
    etf_targets: pd.DataFrame,
    allocation: pd.DataFrame,
    cost_bps: dict[str, float],
    cash_rate: pd.Series | None = None,
    delay_bars: int = 0,
    extra_etf_increment: pd.Series | None = None,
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
        if extra_etf_increment is not None:
            extra_etf_increment = extra_etf_increment.shift(delay_bars).fillna(0.0)
    rows = []
    prev_target = pd.Series(0.0, index=tickers)
    interest_total = 0.0
    fee_total = 0.0
    n = len(calendar)
    et_cols = list(etf_targets.columns)
    for i, dt in enumerate(calendar):
        prices = opens.loc[dt, tickers]
        nav_start = float(account.cash) if i == 0 else account.nav(prices)
        et_target = et.loc[dt] * float(alloc.loc[dt, "defensive"])
        if extra_etf_increment is not None:
            increment = float(extra_etf_increment.loc[dt])
            direction = et.loc[dt]
            if float(direction.sum()) > 1e-12 and increment > 0:
                et_target = et_target + increment * (direction / float(direction.sum()))
        target = pd.concat([eq.loc[dt] * float(alloc.loc[dt, "equity"]), et_target]).reindex(tickers).fillna(0.0)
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
                interest = cash_interest_amount(
                    max(account.cash, 0.0),
                    float(cash_rate.loc[dt]),
                    dt,
                    calendar[i + 1],
                )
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
                "traded": traded,
                "nav": nav_end,
                "nav_start": nav_start,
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


__all__ = ["applied_equity_weights", "simulate_combined_account"]
