"""Forward cash intervals, cost basis, and accounting identity."""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal

from src.event_alpha_v72.cash import actual_actual_fraction


@dataclass(frozen=True)
class CashInterval:
    start_session: str
    end_session: str
    opening_cash: Decimal
    known_annual_rate: Decimal
    rate_known_at: str


def completed_interest(interval: CashInterval) -> Decimal:
    if interval.opening_cash < 0:
        raise ValueError("Negative cash")
    if str(interval.rate_known_at) >= str(interval.start_session):
        raise ValueError("Rate was not known by interval start")
    if str(interval.end_session) <= str(interval.start_session):
        raise ValueError("Interval has not ended")
    effective = max(Decimal("0"), interval.known_annual_rate - Decimal("0.005"))
    fraction = Decimal(str(actual_actual_fraction(interval.start_session, interval.end_session)))
    return interval.opening_cash * effective * fraction


def apply_fill(shares, average_cost, delta, execution_price):
    shares = Decimal(str(shares))
    average_cost = Decimal(str(average_cost))
    delta = Decimal(str(delta))
    price = Decimal(str(execution_price))
    if price <= 0:
        raise ValueError("Invalid execution price")
    new_shares = shares + delta
    if new_shares < Decimal("-0.00000001"):
        raise ValueError("Short position prohibited")
    realized = Decimal("0")
    if delta > 0:
        total_basis = shares * average_cost + delta * price
        new_average = total_basis / new_shares
    elif delta < 0:
        sold = -delta
        realized = sold * (price - average_cost)
        new_average = average_cost if new_shares > 0 else Decimal("0")
    else:
        new_average = average_cost
    return {
        "shares": max(Decimal("0"), new_shares),
        "average_cost": new_average,
        "gross_realized_pnl": realized,
    }


def unrealized_pnl(shares, average_cost, market_price):
    return Decimal(str(shares)) * (Decimal(str(market_price)) - Decimal(str(average_cost)))


def complete_target_weights(existing_positions, desired_targets):
    tickers = sorted(set(existing_positions) | set(desired_targets))
    targets = {}
    for ticker in tickers:
        value = float(desired_targets.get(ticker, 0.0))
        if not math.isfinite(value):
            raise ValueError(f"Invalid target for {ticker}")
        if value < -1e-12:
            raise ValueError(f"Negative target for {ticker}")
        targets[ticker] = max(0.0, value)
    if sum(targets.values()) > 1.0 + 1e-10:
        raise ValueError("Gross exposure exceeds 100%")
    return targets


def accounting_identity(
    initial_capital,
    realized_pnl,
    unrealized,
    interest,
    fees,
    distributions=0.0,
    external_cash_flows=0.0,
):
    return (
        float(initial_capital)
        + float(realized_pnl)
        + float(unrealized)
        + float(interest)
        + float(distributions)
        - float(fees)
        + float(external_cash_flows)
    )
