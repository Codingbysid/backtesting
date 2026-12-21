"""Physical combined account with an explicit cash ledger."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha_v71.trend import execution_schedule
from src.event_alpha_v72.cash import cash_interest_amount
from src.event_alpha_v72.config import START_NAV
from src.event_alpha_v8.account import FastAccount
from src.event_alpha_v81.cash import physical_capital_snapshot
from src.event_alpha_v81.covariance import completed_return_window, forecast_volatility, regularized_covariance
from src.event_alpha_v81.idle import idle_increment_at
from src.event_alpha_v81.overlay import reduce_to_volatility_target, risk_constrained_overlay


def _shift(frame, delay_bars):
    if not delay_bars:
        return frame
    return frame.shift(delay_bars).fillna(0.0)


def simulate_physical_book(
    opens: pd.DataFrame,
    equity_weights: pd.DataFrame,
    etf_targets: pd.DataFrame,
    allocation: pd.DataFrame,
    cost_bps: dict,
    cash_rate=None,
    haircut: float = 0.005,
    delay_bars: int = 0,
    mode: str = "combination",
    equity_returns=None,
    defensive_returns=None,
    instrument_returns: pd.DataFrame | None = None,
    etf_closes: pd.DataFrame | None = None,
    deployment_fraction: float = 0.50,
    target_vol: float = 0.08,
):
    calendar = opens.index
    eq_cols = list(equity_weights.columns)
    et_cols = list(etf_targets.columns)
    tickers = eq_cols + et_cols
    account = FastAccount(tickers, cost_bps)
    eq = _shift(equity_weights.reindex(calendar).fillna(0.0), delay_bars)
    et = _shift(etf_targets.reindex(calendar).fillna(0.0), delay_bars)
    alloc = _shift(allocation.reindex(calendar).fillna(0.0), delay_bars)
    schedule = None
    if mode == "priority" and etf_closes is not None:
        schedule = execution_schedule(etf_closes.index, calendar, delay_bars=delay_bars)

    rows = []
    holdings = []
    prev_target = np.zeros(len(tickers))
    n = len(calendar)
    px_frame = opens[tickers]
    n_eq = len(eq_cols)
    risk_scales = []
    overlay_state = {"etf": np.zeros(len(et_cols))}

    for i, dt in enumerate(calendar):
        px = px_frame.loc[dt].to_numpy(dtype=float)
        nav_start = account.cash if i == 0 else account.nav(px)
        equity_alloc = float(alloc.loc[dt, "equity"]) if "equity" in alloc.columns else 1.0
        defensive_alloc = float(alloc.loc[dt, "defensive"]) if "defensive" in alloc.columns else 0.0
        eq_w = eq.loc[dt].to_numpy(dtype=float)
        et_w = et.loc[dt].to_numpy(dtype=float)
        risk_scale = 1.0
        increment = 0.0
        forecast = np.nan
        legacy_proxy = 1.0 - equity_alloc - defensive_alloc
        target_meta = {}

        if mode == "priority":
            target, risk_scale, forecast, increment, target_meta = _priority_target(
                i,
                dt,
                account,
                px,
                nav_start,
                eq_w,
                et_w,
                eq_cols,
                et_cols,
                instrument_returns,
                schedule,
                deployment_fraction,
                target_vol,
                overlay_state,
            )
            equity_alloc = 1.0
            defensive_alloc = 0.0
            legacy_proxy = np.nan
        else:
            base_eq = eq_w * equity_alloc
            base_et = et_w * defensive_alloc
            if mode in {"idle_proxy", "idle_physical"}:
                base_target = np.concatenate([base_eq, base_et])
                if mode == "idle_proxy":
                    available = max(0.0, legacy_proxy)
                else:
                    # Cash that remains after the base combination is funded, before overlay fees.
                    available = max(0.0, 1.0 - float(base_target.sum()))
                    fee_reserve = available * deployment_fraction * 0.0005
                    available = max(0.0, available - fee_reserve)
                increment = idle_increment_at(
                    equity_alloc,
                    defensive_alloc,
                    available,
                    equity_returns,
                    defensive_returns,
                    i,
                    deployment_fraction=deployment_fraction,
                    target_vol=target_vol,
                )
                if float(et_w.sum()) > 1e-12 and increment > 0:
                    base_et = base_et + increment * (et_w / float(et_w.sum()))
            target = np.concatenate([base_eq, base_et])
            if target.sum() > 1.0 + 1e-10:
                target = target / target.sum()

        fees = 0.0
        if i == n - 1:
            # Match the frozen V7.2/V8 convention: apply the final target, then liquidate once.
            if np.abs(target - prev_target).sum() > 1e-12 or i == 0:
                fees = account.rebalance(dt, px, target)
            fees += account.rebalance(dt, px, np.zeros(len(tickers)), reason="terminal_liquidation")
            interest = 0.0
            nav_end = account.cash
            marked = np.zeros(len(tickers))
            cash_after = account.cash
        else:
            traded = np.abs(target - prev_target).sum() > 1e-12 or i == 0
            if mode == "priority":
                traded = traded or bool(target_meta.get("force_trade"))
            if traded:
                fees = account.rebalance(dt, px, target)
                prev_target = target
            marked = account.shares * np.where(np.isfinite(px), px, 0.0)
            cash_after = account.cash
            post_nav = float(cash_after + marked.sum())
            snap = physical_capital_snapshot(
                post_nav,
                marked[:n_eq],
                marked[n_eq:],
                cash_after,
            )
            interest = 0.0
            if cash_rate is not None:
                interest = cash_interest_amount(
                    max(account.cash, 0.0),
                    float(cash_rate.loc[dt]),
                    dt,
                    calendar[i + 1],
                    annual_haircut=haircut,
                )
                account.cash += interest
            nav_end = account.nav(px_frame.iloc[i + 1].to_numpy(dtype=float))

        if i < n - 1:
            equity_value = float(marked[:n_eq].sum())
            defensive_value = float(marked[n_eq:].sum())
            gross = (equity_value + defensive_value) / (equity_value + defensive_value + cash_after) if (equity_value + defensive_value + cash_after) else 0.0
            deployable = snap["deployable_cash_weight"]
            physical_cash = snap["cash_weight"]
            equity_exposure = snap["equity_exposure"]
            defensive_exposure = snap["defensive_exposure"]
        else:
            equity_value = 0.0
            defensive_value = 0.0
            gross = 0.0
            deployable = 1.0
            physical_cash = 1.0
            equity_exposure = 0.0
            defensive_exposure = 0.0

        rows.append(
            {
                "date": dt,
                "net_ret": nav_end / nav_start - 1.0,
                "cost_ret": fees / nav_start if nav_start else 0.0,
                "interest_ret": interest / nav_start if nav_start else 0.0,
                "cash": cash_after if i < n - 1 else account.cash,
                "cash_weight": physical_cash,
                "cash_weight_marked": (account.cash / nav_end) if nav_end else 1.0,
                "deployable_cash_weight": deployable,
                "legacy_proxy": legacy_proxy,
                "equity_allocation": equity_alloc,
                "defensive_allocation": defensive_alloc,
                "equity_exposure": equity_exposure,
                "defensive_exposure": defensive_exposure,
                "gross_exposure": gross,
                "idle_increment": increment,
                "risk_scale": risk_scale,
                "forecast_vol": forecast,
                "nav": nav_end,
                "nav_start": nav_start,
                "fees": fees,
                "interest": interest,
            }
        )
        holdings.append(marked if i < n - 1 else np.zeros(len(tickers)))
        risk_scales.append(risk_scale)

    daily = pd.DataFrame(rows).set_index("date")
    holding_frame = pd.DataFrame(holdings, index=calendar, columns=tickers)
    return {
        "daily": daily,
        "trades": pd.DataFrame(account.trades),
        "holdings": holding_frame,
        "fees": float(daily["fees"].sum()),
        "interest": float(daily["interest"].sum()),
        "risk_scale": pd.Series(risk_scales, index=calendar),
        "ending_nav": float(daily["nav"].iloc[-1]),
    }


def _covered_names(history, names, min_periods=63):
    covered = []
    for name in names:
        if name not in history.columns:
            continue
        finite = int(np.isfinite(history[name].to_numpy(dtype=float)).sum())
        if finite >= min_periods:
            covered.append(name)
    return covered


def _priority_target(
    i,
    dt,
    account,
    px,
    nav_start,
    eq_w,
    et_w,
    eq_cols,
    et_cols,
    instrument_returns,
    schedule,
    deployment_fraction,
    target_vol,
    overlay_state,
):
    n_eq = len(eq_cols)
    equity_target = np.array(eq_w, dtype=float)
    forecast = np.nan
    risk_scale = 1.0
    increment = 0.0
    history = None if instrument_returns is None else completed_return_window(instrument_returns, i)

    equity_names = [eq_cols[j] for j, value in enumerate(equity_target) if value > 1e-12]
    if history is not None and equity_names:
        covered = _covered_names(history, equity_names)
        for name in equity_names:
            if name not in covered:
                equity_target[eq_cols.index(name)] = 0.0
        if covered:
            eq_cov = regularized_covariance(history, covered)
            if eq_cov is not None:
                local = np.array([equity_target[eq_cols.index(name)] for name in covered])
                reduced, risk_scale, start_vol = reduce_to_volatility_target(local, eq_cov, target_vol)
                forecast = start_vol
                for name, value in zip(covered, reduced):
                    equity_target[eq_cols.index(name)] = value

    weekly = i == 0
    if schedule is not None and dt in schedule.index:
        weekly = bool(schedule.loc[dt, "execute"]) and pd.notna(schedule.loc[dt, "decision_date"])

    capacity = max(0.0, 1.0 - float(equity_target.sum()))
    etf_target = np.array(overlay_state["etf"], dtype=float)
    eligible = [et_cols[j] for j, value in enumerate(et_w) if value > 1e-12]

    if weekly:
        etf_target = np.zeros(len(et_cols))
        if history is not None and eligible and capacity > 1e-12 and float(et_w.sum()) > 1e-12:
            covered_eq = [eq_cols[j] for j, value in enumerate(equity_target) if value > 1e-12]
            covered_et = _covered_names(history, eligible)
            if len(covered_et) == len(eligible):
                names = covered_eq + covered_et
                full_cov = regularized_covariance(history, names) if names else None
                if full_cov is not None:
                    current = []
                    direction = []
                    for name in names:
                        if name in eq_cols:
                            current.append(float(equity_target[eq_cols.index(name)]))
                            direction.append(0.0)
                        else:
                            current.append(0.0)
                            direction.append(float(et_w[et_cols.index(name)]))
                    increment = risk_constrained_overlay(
                        current,
                        direction,
                        full_cov,
                        capacity,
                        deployment_fraction,
                        target_vol=target_vol,
                    )
                    direction_sum = float(sum(direction))
                    if direction_sum > 1e-12 and increment > 0:
                        for name, share in zip(covered_et, direction[-len(covered_et) :]):
                            etf_target[et_cols.index(name)] = increment * share / direction_sum
                    proposed = np.array(current) + increment * (
                        np.array(direction) / direction_sum if direction_sum > 1e-12 else 0.0
                    )
                    forecast = forecast_volatility(proposed, full_cov)
        overlay_state["etf"] = etf_target.copy()
    else:
        # Hold the last weekly overlay, and release it first when equity needs the capital.
        if float(etf_target.sum()) > capacity + 1e-12:
            if float(etf_target.sum()) > 1e-12:
                etf_target = etf_target * (capacity / float(etf_target.sum()))
            overlay_state["etf"] = etf_target.copy()

    if float(etf_target.sum()) > capacity + 1e-12 and float(etf_target.sum()) > 1e-12:
        etf_target = etf_target * (capacity / float(etf_target.sum()))
        overlay_state["etf"] = etf_target.copy()

    target = np.concatenate([equity_target, etf_target])
    if target.sum() > 1.0 + 1e-10:
        overflow = float(target.sum() - 1.0)
        etf_sum = float(target[n_eq:].sum())
        if etf_sum > 0:
            cut = min(overflow, etf_sum)
            target[n_eq:] *= max(etf_sum - cut, 0.0) / etf_sum
        if target.sum() > 1.0 + 1e-10:
            equity_sum = float(target[:n_eq].sum())
            if equity_sum > 1.0:
                target[:n_eq] *= 1.0 / equity_sum
                target[n_eq:] = 0.0
    force_trade = True
    return target, risk_scale, forecast, increment, {"force_trade": force_trade, "weekly": weekly}
