"""Faster self-financing account used only by V8."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha_v72.cash import cash_interest_amount
from src.event_alpha_v72.config import START_NAV


class FastAccount:
    def __init__(self, tickers, cost_bps, initial_nav=START_NAV):
        self.tickers = list(tickers)
        self.cost = np.array([cost_bps[t] / 10_000.0 for t in self.tickers], dtype=float)
        self.cash = float(initial_nav)
        self.shares = np.zeros(len(self.tickers), dtype=float)
        self.trades = []

    def nav(self, prices):
        px = np.asarray(prices, dtype=float)
        held = np.abs(self.shares) > 1e-12
        if held.any() and (not np.isfinite(px[held]).all() or (px[held] <= 0).any()):
            raise ValueError("Missing active price")
        marked = np.where(held, self.shares * px, 0.0)
        return float(self.cash + marked.sum())

    def rebalance(self, date, prices, target, reason="rebalance"):
        px = np.asarray(prices, dtype=float)
        w = np.asarray(target, dtype=float)
        if (w < -1e-15).any() or w.sum() > 1.0 + 1e-10:
            raise ValueError("Invalid target")
        need = (np.abs(self.shares) > 1e-12) | (w > 1e-15)
        if need.any() and (not np.isfinite(px[need]).all() or (px[need] <= 0).any()):
            raise ValueError("Non-finite execution price")
        before = self.nav(px)
        current = self.shares * np.where(np.isfinite(px), px, 0.0)
        lo, hi = 0.0, before
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            fee = float(np.abs(w * mid - current) @ self.cost)
            if mid + fee - before > 0:
                hi = mid
            else:
                lo = mid
        after_target = 0.5 * (lo + hi)
        desired = w * after_target
        delta = desired - current
        fees = float(np.abs(delta) @ self.cost)
        new_shares = np.zeros_like(self.shares)
        for i in range(len(self.tickers)):
            if w[i] > 0:
                new_shares[i] = desired[i] / px[i]
        new_cash = self.cash - float(delta.sum()) - fees
        if new_cash < -1e-6:
            raise ValueError("Negative cash")
        for i, ticker in enumerate(self.tickers):
            if abs(delta[i]) < 1e-9:
                continue
            self.trades.append(
                {
                    "date": pd.Timestamp(date),
                    "ticker": ticker,
                    "reason": reason,
                    "shares_before": float(self.shares[i]),
                    "shares_after": float(new_shares[i]),
                    "fee": abs(float(delta[i])) * float(self.cost[i]),
                    "new_entry": bool(self.shares[i] <= 1e-12 and new_shares[i] > 1e-12),
                }
            )
        self.shares = new_shares
        self.cash = float(max(new_cash, 0.0))
        after = self.nav(px)
        if abs(after - (before - fees)) > 1e-5:
            raise ValueError("NAV reconciliation failed")
        return fees


def simulate_book(opens, equity_weights, etf_targets, allocation, cost_bps, cash_rate=None, delay_bars=0, extra_defensive=None):
    calendar = opens.index
    tickers = list(equity_weights.columns) + list(etf_targets.columns)
    account = FastAccount(tickers, cost_bps)
    eq = equity_weights.reindex(calendar).fillna(0.0)
    et = etf_targets.reindex(calendar).fillna(0.0)
    alloc = allocation.reindex(calendar).fillna(0.0)
    extra = None if extra_defensive is None else extra_defensive.reindex(calendar).fillna(0.0)
    if delay_bars:
        eq = eq.shift(delay_bars).fillna(0.0)
        et = et.shift(delay_bars).fillna(0.0)
        alloc = alloc.shift(delay_bars).fillna(0.0)
        if extra is not None:
            extra = extra.shift(delay_bars).fillna(0.0)
    rows = []
    prev = np.zeros(len(tickers))
    n = len(calendar)
    px_frame = opens[tickers]
    for i, dt in enumerate(calendar):
        px = px_frame.loc[dt].to_numpy(dtype=float)
        nav_start = account.cash if i == 0 else account.nav(px)
        et_w = et.loc[dt].to_numpy(dtype=float) * float(alloc.loc[dt, "defensive"])
        if extra is not None and float(et.loc[dt].sum()) > 1e-12:
            et_w = et_w + float(extra.loc[dt]) * (et.loc[dt].to_numpy(dtype=float) / float(et.loc[dt].sum()))
        target = np.concatenate([eq.loc[dt].to_numpy(dtype=float) * float(alloc.loc[dt, "equity"]), et_w])
        if target.sum() > 1.0 + 1e-10:
            target = target / target.sum()
        fees = 0.0
        if np.abs(target - prev).sum() > 1e-12 or i == 0:
            fees = account.rebalance(dt, px, target)
            prev = target
        interest = 0.0
        if i < n - 1:
            if cash_rate is not None:
                interest = cash_interest_amount(max(account.cash, 0.0), float(cash_rate.loc[dt]), dt, calendar[i + 1])
                account.cash += interest
            nav_end = account.nav(px_frame.iloc[i + 1].to_numpy(dtype=float))
        else:
            fees += account.rebalance(dt, px, np.zeros(len(tickers)), reason="terminal_liquidation")
            nav_end = account.cash
        rows.append(
            {
                "date": dt,
                "net_ret": nav_end / nav_start - 1.0,
                "cost_ret": fees / nav_start,
                "interest_ret": interest / nav_start,
                "cash_weight": account.cash / nav_end if nav_end else 1.0,
                "nav": nav_end,
                "nav_start": nav_start,
            }
        )
    daily = pd.DataFrame(rows).set_index("date")
    return {"daily": daily, "trades": pd.DataFrame(account.trades), "fees": float(daily["cost_ret"].mul(daily["nav_start"]).sum()), "interest": float(daily["interest_ret"].mul(daily["nav_start"]).sum())}
