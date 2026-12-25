"""Persistent physical paper account using the V8 FastAccount conventions."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha_v72.cash import cash_interest_amount
from src.event_alpha_v8.account import FastAccount
from src.event_alpha_v81.cash import physical_capital_snapshot


class PaperAccount:
    def __init__(self, tickers, cost_bps, initial_nav=100_000.0, cash=None, shares=None):
        self.tickers = list(tickers)
        self.inner = FastAccount(self.tickers, cost_bps, initial_nav=initial_nav)
        if cash is not None:
            self.inner.cash = float(cash)
        if shares is not None:
            arr = np.asarray(shares, dtype=float)
            if len(arr) != len(self.tickers):
                raise ValueError("Share vector length mismatch")
            self.inner.shares = arr.copy()

    @property
    def cash(self):
        return float(self.inner.cash)

    @cash.setter
    def cash(self, value):
        if value < -1e-8:
            raise ValueError("Negative cash prohibited")
        self.inner.cash = float(max(value, 0.0))

    @property
    def shares(self):
        return self.inner.shares

    def nav(self, prices):
        return self.inner.nav(prices)

    def rebalance(self, date, prices, target, reason="rebalance"):
        return self.inner.rebalance(date, prices, target, reason=reason)

    def accrue_interest(self, known_annual_rate, start, end, haircut=0.005):
        interest = cash_interest_amount(max(self.cash, 0.0), float(known_annual_rate), start, end, annual_haircut=haircut)
        self.cash = self.cash + interest
        return float(interest)

    def snapshot(self, prices, equity_count):
        px = np.asarray(prices, dtype=float)
        marked = self.shares * np.where(np.isfinite(px), px, 0.0)
        nav = float(self.cash + marked.sum())
        snap = physical_capital_snapshot(nav, marked[:equity_count], marked[equity_count:], self.cash)
        return {
            "nav": nav,
            "cash": self.cash,
            "equity_value": float(marked[:equity_count].sum()),
            "etf_value": float(marked[equity_count:].sum()),
            "marked": marked,
            **snap,
        }


def combination_target(equity_weights, etf_targets, equity_alloc, defensive_alloc):
    eq = np.asarray(equity_weights, dtype=float) * float(equity_alloc)
    et = np.asarray(etf_targets, dtype=float) * float(defensive_alloc)
    target = np.concatenate([eq, et])
    if target.sum() > 1.0 + 1e-10:
        target = target / target.sum()
    if (target < -1e-15).any():
        raise ValueError("Negative target")
    return target
