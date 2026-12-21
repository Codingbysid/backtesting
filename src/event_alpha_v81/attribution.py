"""Combined-book event subledger. Counts come from applied notionals."""

from __future__ import annotations

import numpy as np
import pandas as pd


def _applied_weight(lot, i, scale, allocation_equity, risk_scale) -> float:
    return (
        float(lot.base_weight)
        * float(scale.iloc[i])
        * float(allocation_equity.iloc[i])
        * float(risk_scale.iloc[i])
    )


def attribute_combined_events(
    plans,
    calendar,
    opens: pd.DataFrame,
    scale: pd.Series,
    allocation_equity: pd.Series,
    nav_start: pd.Series,
    risk_scale: pd.Series | None = None,
    signal_dates: dict | None = None,
    cost_bps: float = 15.0,
    holdings: pd.DataFrame | None = None,
    trades: pd.DataFrame | None = None,
) -> pd.DataFrame:
    calendar = pd.DatetimeIndex(calendar)
    n = len(calendar)
    rate = cost_bps / 10_000.0
    scale = scale.reindex(calendar).astype(float)
    allocation_equity = allocation_equity.reindex(calendar).astype(float)
    nav_start = nav_start.reindex(calendar).astype(float)
    risk_scale = pd.Series(1.0, index=calendar) if risk_scale is None else risk_scale.reindex(calendar).fillna(1.0).astype(float)
    signal_dates = signal_dates or {}

    active = []
    for lot in plans:
        entry = int(lot.entry_idx)
        exit_i = min(int(lot.exit_idx), n - 1)
        if entry >= n - 1 or exit_i <= entry:
            continue
        active.append((lot, entry, exit_i))

    # Net ticker weights and lot turnover, so overlapping lots share one physical fee.
    fee_parts = {str(lot.trade_id): {"entry": 0.0, "exit": 0.0, "resize": 0.0, "allocation": 0.0} for lot, _, _ in active}
    by_ticker_day = {}
    for lot, entry, exit_i in active:
        prev = 0.0
        prev_alloc = None
        for i in range(entry, exit_i + 1):
            weight = 0.0 if i == exit_i else _applied_weight(lot, i, scale, allocation_equity, risk_scale)
            alloc_now = None if i == exit_i else float(allocation_equity.iloc[i])
            by_ticker_day.setdefault((lot.ticker, i), []).append(
                {
                    "event_id": str(lot.trade_id),
                    "weight": weight,
                    "prev": prev,
                    "alloc": alloc_now,
                    "prev_alloc": prev_alloc,
                    "entry": i == entry,
                    "exit": i == exit_i,
                }
            )
            prev = weight
            prev_alloc = alloc_now

    for (ticker, i), parts in by_ticker_day.items():
        net_change = sum(part["weight"] - part["prev"] for part in parts)
        gross_turnover = sum(abs(part["weight"] - part["prev"]) for part in parts)
        if gross_turnover <= 1e-15:
            continue
        nav = float(nav_start.iloc[min(i, n - 1)])
        physical_fee = abs(net_change) * rate * nav
        for part in parts:
            fee = physical_fee * abs(part["weight"] - part["prev"]) / gross_turnover
            bucket = fee_parts[part["event_id"]]
            if part["entry"]:
                bucket["entry"] += fee
            elif part["exit"]:
                bucket["exit"] += fee
            else:
                bucket["resize"] += fee
                if part["prev_alloc"] is not None and part["alloc"] is not None and abs(part["alloc"] - part["prev_alloc"]) > 1e-12:
                    bucket["allocation"] += fee

    rows = []
    for lot, entry, exit_i in active:
        gross = 0.0
        capital_days = 0.0
        capitals = []
        initial_notional = 0.0
        entry_shares = 0.0
        for i in range(entry, exit_i):
            weight = _applied_weight(lot, i, scale, allocation_equity, risk_scale)
            price = float(opens.iloc[i][lot.ticker])
            next_price = float(opens.iloc[i + 1][lot.ticker])
            if not (np.isfinite(price) and price > 0 and np.isfinite(next_price) and next_price > 0):
                raise ValueError(f"Missing price for attributed event {lot.trade_id}")
            start_nav = float(nav_start.iloc[i])
            ticker_target = 0.0
            for other, other_entry, other_exit in active:
                if other.ticker == lot.ticker and other_entry <= i < other_exit:
                    ticker_target += _applied_weight(other, i, scale, allocation_equity, risk_scale)
            if holdings is not None and lot.ticker in holdings.columns and ticker_target > 1e-15:
                capital = float(holdings.iloc[i][lot.ticker]) * (weight / ticker_target)
            else:
                capital = weight * start_nav
            if i == entry:
                initial_notional = capital
                entry_shares = capital / price if price else 0.0
            gross += capital * (next_price / price - 1.0)
            capital_days += capital
            capitals.append(capital)
        fees = fee_parts[str(lot.trade_id)]
        total_fees = fees["entry"] + fees["exit"] + fees["resize"]
        net = gross - total_fees
        average_capital = capital_days / max(len(capitals), 1)
        signal = signal_dates.get(str(lot.trade_id))
        rows.append(
            {
                "event_id": str(lot.trade_id),
                "ticker": lot.ticker,
                "sleeve": lot.sleeve,
                "signal_timestamp": pd.Timestamp(signal) if signal is not None and pd.notna(signal) else pd.NaT,
                "execution_timestamp": calendar[entry],
                "entry_date": calendar[entry],
                "exit_date": calendar[min(exit_i, n - 1)],
                "initial_applied_notional": float(initial_notional),
                "applied_notional": float(initial_notional),
                "daily_applied_shares": float(entry_shares),
                "daily_capital": float(average_capital),
                "entry_fees": float(fees["entry"]),
                "exit_fees": float(fees["exit"]),
                "resize_fees": float(fees["resize"]),
                "allocation_fees": float(fees["allocation"]),
                "gross_pnl": float(gross),
                "fees": float(total_fees),
                "net_pnl": float(net),
                "capital_days": float(capital_days),
                "event_return": float(net / initial_notional) if initial_notional > 1e-8 else np.nan,
                "portfolio_contribution": float(net),
                "asset_type": "equity",
                "is_new_event": True,
                "execution_date": calendar[entry],
            }
        )
    ledger = pd.DataFrame(rows)
    if holdings is not None and trades is not None and not ledger.empty:
        ledger = _assign_physical_fees(ledger, plans, calendar, scale, allocation_equity, risk_scale, trades)
    return ledger


def _assign_physical_fees(ledger, plans, calendar, scale, allocation_equity, risk_scale, trades):
    """Charge each equity ticker's physical fee once and split it across overlapping lots."""
    n = len(calendar)
    fee_by_event = {event_id: 0.0 for event_id in ledger["event_id"]}
    entry_fee = {event_id: 0.0 for event_id in ledger["event_id"]}
    exit_fee = {event_id: 0.0 for event_id in ledger["event_id"]}
    resize_fee = {event_id: 0.0 for event_id in ledger["event_id"]}
    trades = trades.copy()
    trades["date"] = pd.to_datetime(trades["date"])
    equity_trades = trades.loc[trades["ticker"].isin(set(ledger["ticker"]))]
    active = []
    for lot in plans:
        entry = int(lot.entry_idx)
        exit_i = min(int(lot.exit_idx), n - 1)
        if entry >= n - 1 or exit_i <= entry:
            continue
        active.append((lot, entry, exit_i))
    for (dt, ticker), part in equity_trades.groupby(["date", "ticker"]):
        if dt not in calendar:
            continue
        i = int(calendar.get_loc(dt))
        physical_fee = float(part["fee"].sum())
        weights = []
        for lot, entry, exit_i in active:
            if lot.ticker != ticker:
                continue
            if entry <= i < exit_i:
                weights.append((str(lot.trade_id), _applied_weight(lot, i, scale, allocation_equity, risk_scale), "hold"))
            elif i == exit_i:
                weights.append((str(lot.trade_id), _applied_weight(lot, max(exit_i - 1, 0), scale, allocation_equity, risk_scale), "exit"))
        total = sum(abs(weight) for _, weight, _ in weights)
        if total <= 1e-15 or physical_fee == 0:
            continue
        for event_id, weight, kind in weights:
            fee = physical_fee * abs(weight) / total
            fee_by_event[event_id] += fee
            if kind == "exit":
                exit_fee[event_id] += fee
            elif i == next(entry for lot, entry, exit_i in active if str(lot.trade_id) == event_id):
                entry_fee[event_id] += fee
            else:
                resize_fee[event_id] += fee
    out = ledger.copy()
    out["fees"] = out["event_id"].map(fee_by_event).astype(float)
    out["entry_fees"] = out["event_id"].map(entry_fee).astype(float)
    out["exit_fees"] = out["event_id"].map(exit_fee).astype(float)
    out["resize_fees"] = out["event_id"].map(resize_fee).astype(float)
    out["net_pnl"] = out["gross_pnl"] - out["fees"]
    out["event_return"] = np.where(out["applied_notional"] > 1e-8, out["net_pnl"] / out["applied_notional"], np.nan)
    out["portfolio_contribution"] = out["net_pnl"]
    return out


def funded_expectancy(ledger: pd.DataFrame):
    if ledger is None or ledger.empty:
        return None
    funded = ledger.loc[ledger["applied_notional"] > 1e-8]
    if funded.empty or not np.isfinite(funded["event_return"].to_numpy(dtype=float)).any():
        return None
    return float(funded["event_return"].mean())


def sleeve_pnl_from_holdings(holdings: pd.DataFrame, opens: pd.DataFrame, equity_columns, etf_columns) -> dict:
    equity_gross = 0.0
    etf_gross = 0.0
    calendar = holdings.index
    for i in range(len(calendar) - 1):
        dt = calendar[i]
        nxt = calendar[i + 1]
        for column in equity_columns:
            value = float(holdings.loc[dt, column])
            if abs(value) <= 1e-12:
                continue
            px0 = float(opens.loc[dt, column])
            px1 = float(opens.loc[nxt, column])
            equity_gross += value * (px1 / px0 - 1.0)
        for column in etf_columns:
            value = float(holdings.loc[dt, column])
            if abs(value) <= 1e-12:
                continue
            px0 = float(opens.loc[dt, column])
            px1 = float(opens.loc[nxt, column])
            etf_gross += value * (px1 / px0 - 1.0)
    return {"equity_gross": equity_gross, "etf_gross": etf_gross}


def reconcile_book(equity_net, etf_net, interest, nav_change, tol=25.0):
    explained = float(equity_net) + float(etf_net) + float(interest)
    gap = float(nav_change) - explained
    return {
        "equity_net": float(equity_net),
        "etf_net": float(etf_net),
        "interest": float(interest),
        "explained": explained,
        "nav_change": float(nav_change),
        "gap": gap,
        "reconciled": abs(gap) <= tol,
    }
