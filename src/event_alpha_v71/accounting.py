"""Self-financing long-only account with per-instrument costs."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class LongOnlyAccount:
    tickers: list[str]
    initial_nav: float = 100_000.0
    cost_bps: float | dict[str, float] = 5.0

    cash: float = field(init=False)
    shares: pd.Series = field(init=False)
    trades: list = field(default_factory=list)

    def __post_init__(self):
        self.cash = float(self.initial_nav)
        self.shares = pd.Series(0.0, index=self.tickers, dtype="float64")
        if isinstance(self.cost_bps, dict):
            missing = [t for t in self.tickers if t not in self.cost_bps]
            if missing:
                raise ValueError(f"Missing cost rate for {missing[:5]}")

    def _rate(self, ticker: str) -> float:
        if isinstance(self.cost_bps, dict):
            return float(self.cost_bps[ticker]) / 10_000.0
        return float(self.cost_bps) / 10_000.0

    def _prices(self, prices):
        p = prices.reindex(self.tickers).astype(float)
        held = self.shares.abs() > 1e-12
        check = p[held]
        if len(check) and (not np.isfinite(check.to_numpy()).all() or (check <= 0).any()):
            raise ValueError("Non-finite or non-positive price for a held instrument")
        # Unheld names may be unpriced. Execution still requires a valid price for any traded name.
        return p

    def _execution_prices(self, prices, target_weights):
        p = self._prices(prices)
        w = pd.Series(target_weights, dtype="float64").reindex(self.tickers, fill_value=0.0)
        need = (self.shares.abs() > 1e-12) | (w.abs() > 1e-15)
        traded = p[need]
        if len(traded) and (not np.isfinite(traded.to_numpy()).all() or (traded <= 0).any()):
            raise ValueError("Non-finite execution price")
        return p

    def nav(self, prices):
        p = self._prices(prices)
        marked = self.shares * p.fillna(0.0)
        if ((self.shares.abs() > 1e-12) & ~np.isfinite(p)).any():
            raise ValueError("Missing active price")
        return float(self.cash + marked.sum())

    def weights(self, prices):
        p = self._prices(prices)
        value = self.nav(p)
        if value <= 0:
            raise ValueError("Non-positive NAV")
        return self.shares.mul(p.fillna(0.0)).div(value)

    def rebalance(self, date, prices, target_weights, reason="rebalance"):
        w = pd.Series(target_weights, dtype="float64")
        if not w.index.is_unique:
            raise ValueError("Duplicate target ticker")
        if not w.index.isin(self.tickers).all():
            raise ValueError("Unknown target ticker")
        w = w.reindex(self.tickers, fill_value=0.0)
        if not np.isfinite(w.to_numpy()).all():
            raise ValueError("Invalid target weights")
        if (w < -1e-15).any():
            raise ValueError("Negative long-only weight")
        w = w.clip(lower=0.0)
        if float(w.sum()) > 1.0 + 1e-10:
            raise ValueError("Leverage is not permitted")

        p = self._execution_prices(prices, w)
        before = self.nav(p)
        current_values = self.shares * p.fillna(0.0)

        lo = 0.0
        hi = before
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            turnover_fee = 0.0
            for ticker in self.tickers:
                delta = float(w[ticker] * mid - current_values[ticker])
                turnover_fee += abs(delta) * self._rate(ticker)
            residual = mid + turnover_fee - before
            if residual > 0.0:
                hi = mid
            else:
                lo = mid

        after_target = 0.5 * (lo + hi)
        desired_values = w * after_target
        delta_values = desired_values - current_values
        fees = 0.0
        for ticker in self.tickers:
            fees += abs(float(delta_values[ticker])) * self._rate(ticker)
        traded_value = float(delta_values.abs().sum())
        new_cash = self.cash - float(delta_values.sum()) - fees
        if new_cash < -1e-6:
            raise ValueError("Negative cash after rebalance")

        old_shares = self.shares.copy()
        new_shares = pd.Series(0.0, index=self.tickers, dtype="float64")
        for ticker in self.tickers:
            if float(w[ticker]) == 0.0 and abs(float(desired_values[ticker])) < 1e-12:
                new_shares[ticker] = 0.0
            else:
                new_shares[ticker] = float(desired_values[ticker]) / float(p[ticker])

        for ticker in self.tickers:
            delta = float(delta_values[ticker])
            if abs(delta) < 1e-9:
                continue
            self.trades.append(
                {
                    "date": pd.Timestamp(date),
                    "ticker": ticker,
                    "reason": reason,
                    "price": float(p[ticker]),
                    "shares_before": float(old_shares[ticker]),
                    "shares_after": float(new_shares[ticker]),
                    "delta_shares": float(new_shares[ticker] - old_shares[ticker]),
                    "traded_notional": abs(delta),
                    "signed_notional": delta,
                    "fee": abs(delta) * self._rate(ticker),
                    "new_entry": bool(old_shares[ticker] <= 1e-12 and new_shares[ticker] > 1e-12),
                }
            )

        self.shares = new_shares
        self.cash = float(max(new_cash, 0.0))
        after = self.nav(p)
        if abs(after - (before - fees)) > 1e-6:
            raise ValueError(f"NAV reconciliation failed: {after} vs {before - fees}")
        gross = float(self.weights(p).abs().sum())
        if gross > 1.0 + 1e-8:
            raise ValueError("Unintended leverage")
        return {
            "nav_before": before,
            "nav_after": after,
            "turnover": traded_value,
            "fees": fees,
            "cash": self.cash,
            "gross_exposure": gross,
        }

    def liquidate(self, date, prices):
        return self.rebalance(
            date=date,
            prices=prices,
            target_weights=pd.Series(0.0, index=self.tickers),
            reason="terminal_liquidation",
        )

    def credit_cash(self, amount: float) -> None:
        if amount < -1e-12:
            raise ValueError("Negative cash credit")
        self.cash += float(amount)
