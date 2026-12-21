"""Defensive ETF trend with warm-up history and optional share accounting."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha_v71.accounting import LongOnlyAccount
from src.event_alpha_v71.config import ETF_COST_BPS, ETF_UNIVERSE, MOM_LOOKBACK, START_NAV, VOL_LOOKBACK


def week_end_mask(calendar: pd.DatetimeIndex) -> pd.Series:
    weeks = pd.Series(calendar.to_period("W-SUN"), index=calendar)
    last = weeks.ne(weeks.shift(-1))
    last.iloc[-1] = True
    return last


def compute_etf_features(closes: pd.DataFrame) -> dict:
    closes = closes[ETF_UNIVERSE].astype(float)
    returns = closes.pct_change(fill_method=None)
    momentum = closes.div(closes.shift(MOM_LOOKBACK)).sub(1.0)
    volatility = returns.shift(1).rolling(VOL_LOOKBACK, min_periods=VOL_LOOKBACK).std(ddof=1)
    eligible = momentum.gt(0) & volatility.gt(0) & np.isfinite(volatility)
    inverse_vol = (1.0 / volatility.where(eligible)).fillna(0.0)
    denominator = inverse_vol.sum(axis=1)
    weights = inverse_vol.div(denominator.replace(0.0, np.nan), axis=0).fillna(0.0)
    return {"momentum": momentum, "volatility": volatility, "weights": weights}


def decision_targets(closes: pd.DataFrame) -> pd.DataFrame:
    features = compute_etf_features(closes)
    weights = features["weights"]
    mask = week_end_mask(closes.index)
    decided = weights.where(mask, np.nan).ffill().fillna(0.0)
    return decided


def execution_schedule(full_calendar: pd.DatetimeIndex, eval_calendar: pd.DatetimeIndex, delay_bars: int = 0) -> pd.DataFrame:
    """Map each evaluation session to the ETF decision executed at that open.

    A pre-evaluation decision may execute on the first evaluation session.
    Holdings and P&L from before the evaluation date are not imported.
    """
    full_calendar = pd.DatetimeIndex(full_calendar)
    eval_calendar = pd.DatetimeIndex(eval_calendar)
    mask = week_end_mask(full_calendar)
    pos = {pd.Timestamp(day): i for i, day in enumerate(full_calendar)}
    pending: dict[pd.Timestamp, pd.Timestamp] = {}
    for decision in full_calendar[mask.to_numpy()]:
        exec_i = pos[pd.Timestamp(decision)] + 1 + int(delay_bars)
        if exec_i < len(full_calendar):
            pending[pd.Timestamp(full_calendar[exec_i])] = pd.Timestamp(decision)

    first_eval = pd.Timestamp(eval_calendar[0])
    carried = None
    for exec_date, decision in pending.items():
        if exec_date <= first_eval and (carried is None or decision > carried):
            carried = decision

    rows = []
    current = None
    for dt in eval_calendar:
        dt = pd.Timestamp(dt)
        execute = False
        if dt == first_eval and carried is not None:
            current = carried
            execute = True
        elif dt in pending and pending[dt] != current:
            current = pending[dt]
            execute = True
        elif dt in pending:
            current = pending[dt]
            execute = True
        rows.append({"date": dt, "decision_date": current, "execute": execute})
    return pd.DataFrame(rows).set_index("date")


def simulate_legacy_weights(
    opens: pd.DataFrame,
    closes: pd.DataFrame,
    eval_calendar: pd.DatetimeIndex,
    warmup: bool,
    cost_multiplier: float = 1.0,
    delay_bars: int = 0,
) -> dict:
    """Constant-weight ETF accounting. warmup=False reproduces the V7 reindexed loader."""
    if warmup:
        use_open = opens
        use_close = closes
    else:
        use_open = opens.reindex(eval_calendar)
        use_close = closes.reindex(eval_calendar)
        if use_open[ETF_UNIVERSE].isna().any().any() or use_close[ETF_UNIVERSE].isna().any().any():
            raise ValueError("ETF cache does not cover the evaluation calendar")
    targets = decision_targets(use_close[ETF_UNIVERSE])
    schedule = execution_schedule(use_close.index, eval_calendar, delay_bars=delay_bars)
    weights = pd.Series(0.0, index=ETF_UNIVERSE)
    one_way = (ETF_COST_BPS / 10_000.0) * cost_multiplier
    rows = []
    new_entries = 0
    rebalances = 0
    eval_open = opens.reindex(eval_calendar)
    n = len(eval_calendar)
    for i, dt in enumerate(eval_calendar):
        cost = 0.0
        entered = 0
        if bool(schedule.loc[dt, "execute"]) and schedule.loc[dt, "decision_date"] is not None and pd.notna(schedule.loc[dt, "decision_date"]):
            decision = pd.Timestamp(schedule.loc[dt, "decision_date"])
            pending = targets.loc[decision, ETF_UNIVERSE].astype(float)
            turnover = float((pending - weights).abs().sum())
            started = [t for t in ETF_UNIVERSE if pending[t] > 1e-12 and weights[t] <= 1e-12]
            entered = len(started)
            new_entries += entered
            if turnover > 1e-12:
                rebalances += 1
            cost += turnover * one_way
            weights = pending
        gross = 0.0
        if i < n - 1:
            for t in ETF_UNIVERSE:
                o0 = float(eval_open.iloc[i][t])
                o1 = float(eval_open.iloc[i + 1][t])
                if weights[t] and np.isfinite(o0) and np.isfinite(o1) and o0 > 0 and o1 > 0:
                    gross += float(weights[t]) * (o1 / o0 - 1.0)
                elif weights[t]:
                    raise ValueError(f"Missing ETF price for held {t} on {dt.date()}")
        rows.append(
            {
                "date": dt,
                "net_ret": gross - cost,
                "gross_ret": gross,
                "cost_ret": cost,
                "gross_exposure": float(weights.sum()),
                "new_entries": entered,
                **{f"w_{t}": float(weights[t]) for t in ETF_UNIVERSE},
            }
        )
    daily = pd.DataFrame(rows).set_index("date")
    return {"daily": daily, "new_entries": new_entries, "rebalances": rebalances, "targets": targets}


def simulate_share_account(
    opens: pd.DataFrame,
    closes: pd.DataFrame,
    eval_calendar: pd.DatetimeIndex,
    cost_multiplier: float = 1.0,
    delay_bars: int = 0,
    liquidate: bool = True,
) -> dict:
    targets = decision_targets(closes[ETF_UNIVERSE])
    schedule = execution_schedule(closes.index, eval_calendar, delay_bars=delay_bars)
    account = LongOnlyAccount(ETF_UNIVERSE, initial_nav=START_NAV, cost_bps=ETF_COST_BPS * cost_multiplier)
    eval_open = opens.reindex(eval_calendar)
    rows = []
    n = len(eval_calendar)
    fees = 0.0
    for i, dt in enumerate(eval_calendar):
        prices = eval_open.loc[dt, ETF_UNIVERSE]
        nav_start = float(account.cash) if i == 0 else account.nav(prices)
        cost = 0.0
        if bool(schedule.loc[dt, "execute"]) and pd.notna(schedule.loc[dt, "decision_date"]):
            decision = pd.Timestamp(schedule.loc[dt, "decision_date"])
            target = targets.loc[decision, ETF_UNIVERSE].astype(float)
            result = account.rebalance(dt, prices, target, reason="weekly_rebalance")
            cost = float(result["fees"])
            fees += cost
        held_weights = account.weights(prices)
        if i < n - 1:
            nav_end = account.nav(eval_open.iloc[i + 1][ETF_UNIVERSE])
        else:
            if liquidate and float(account.shares.abs().sum()) > 0:
                result = account.liquidate(dt, prices)
                cost += float(result["fees"])
                fees += float(result["fees"])
            nav_end = float(account.cash) if liquidate else account.nav(prices)
            held_weights = pd.Series(0.0, index=ETF_UNIVERSE)
        net = nav_end / nav_start - 1.0
        rows.append(
            {
                "date": dt,
                "net_ret": net,
                "gross_ret": net + (cost / nav_start if nav_start else 0.0),
                "cost_ret": cost / nav_start if nav_start else 0.0,
                "gross_exposure": float(held_weights.sum()),
                "cash": float(account.cash),
                "cash_weight": float(account.cash / nav_end) if nav_end else 1.0,
                "nav": float(nav_end),
                **{f"w_{t}": float(held_weights.get(t, 0.0)) for t in ETF_UNIVERSE},
            }
        )
    daily = pd.DataFrame(rows).set_index("date")
    entries = sum(1 for trade in account.trades if trade["new_entry"] and trade["reason"] != "terminal_liquidation")
    return {"daily": daily, "trades": pd.DataFrame(account.trades), "new_entries": entries, "fees": fees, "account": account}
