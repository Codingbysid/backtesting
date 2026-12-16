"""Next-open execution. Decision on close t earns the move from open t+1 to open t+2."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.ccfa_v2.config import COST_BPS, MAX_GROSS, MAX_NAME, TICKERS

LEDGER_COLUMNS = [
    "entry_date",
    "exit_date",
    "initial_weights",
    "final_weights",
    "holding_sessions",
    "gross_pnl",
    "transaction_cost",
    "net_pnl",
    "exit_reason",
]


def _resolve_cost_bps(cols: list[str], cost_bps: dict[str, float] | None) -> pd.Series:
    table = dict(COST_BPS)
    if cost_bps is not None:
        table.update(cost_bps)
    missing = [c for c in cols if c not in table]
    if missing:
        raise ValueError(f"Missing transaction cost bps for tickers: {missing}")
    return pd.Series({c: float(table[c]) for c in cols})


def evaluate_strategy(
    weights: pd.DataFrame,
    opens: pd.DataFrame,
    cost_multiplier: float = 1.0,
    cost_bps: dict[str, float] | None = None,
    max_gross: float = MAX_GROSS,
    max_name: float = MAX_NAME,
    borrow_bps_annual: float = 0.0,
) -> pd.DataFrame:
    cols = list(weights.columns) if cost_bps is not None or set(weights.columns) != set(TICKERS) else list(TICKERS)
    if not cols:
        raise ValueError("Weights must have at least one ticker column")
    if not set(cols).issubset(opens.columns):
        missing = sorted(set(cols) - set(opens.columns))
        raise ValueError(f"Opens missing ticker columns: {missing}")
    bps = _resolve_cost_bps(cols, cost_bps)
    weights = weights.loc[:, cols].astype(float)
    opens = opens.loc[:, cols].astype(float)
    if not weights.index.equals(opens.index):
        raise ValueError("Trading calendars must match")
    if not weights.index.is_unique or not weights.index.is_monotonic_increasing:
        raise ValueError("Expected ordered unique sessions")
    if not np.isfinite(weights.to_numpy()).all():
        raise ValueError("Invalid weights")
    if not np.isfinite(opens.to_numpy()).all() or (opens <= 0).any().any():
        raise ValueError("Invalid open prices")
    if (weights.abs().sum(axis=1) > max_gross + 1e-6).any():
        raise ValueError("Gross exposure exceeded")
    if weights.abs().max().max() > max_name + 1e-6:
        raise ValueError("Ticker exposure exceeded")
    if len(opens) < 3:
        raise ValueError("Insufficient trading sessions")

    forward = opens.shift(-2).div(opens.shift(-1)).sub(1.0)
    held = weights.iloc[:-2].copy()
    rets = forward.iloc[:-2]
    previous = held.shift(1, fill_value=0.0)
    trades = held - previous
    trade_costs = trades.abs().mul(bps / 10_000.0).sum(axis=1) * cost_multiplier
    short_exposure = held.clip(upper=0.0).abs().sum(axis=1)
    borrow_costs = short_exposure * (float(borrow_bps_annual) / 10_000.0 / 252.0) * cost_multiplier
    costs = trade_costs + borrow_costs
    turnover = trades.abs().sum(axis=1)
    # Close whatever is still on at the last settled session.
    costs.iloc[-1] += held.iloc[-1].abs().mul(bps / 10_000.0).sum() * cost_multiplier
    turnover.iloc[-1] += held.iloc[-1].abs().sum()
    gross = (held * rets).sum(axis=1)
    net = gross - costs
    equity = (1.0 + net).cumprod()
    peak = equity.cummax().clip(lower=1.0)
    exposure = held.abs().sum(axis=1)
    entries = (exposure > 0) & (exposure.shift(1, fill_value=0.0) == 0)
    return pd.DataFrame(
        {
            "gross_return": gross,
            "cost": costs,
            "net_return": net,
            "turnover": turnover,
            "exposure": exposure,
            "entry_from_flat": entries.astype(int),
            "equity": equity,
            "drawdown": equity / peak - 1.0,
        }
    )


def build_trade_ledger(
    weights: pd.DataFrame,
    opens: pd.DataFrame,
    path: pd.DataFrame | None = None,
    cost_multiplier: float = 1.0,
    cost_bps: dict[str, float] | None = None,
    max_gross: float = MAX_GROSS,
    max_name: float = MAX_NAME,
    borrow_bps_annual: float = 0.0,
) -> pd.DataFrame:
    """Build a completed-episode trade ledger attributing all entry, rebalance, and exit costs."""
    if path is None:
        path = evaluate_strategy(
            weights,
            opens,
            cost_multiplier=cost_multiplier,
            cost_bps=cost_bps,
            max_gross=max_gross,
            max_name=max_name,
            borrow_bps_annual=borrow_bps_annual,
        )
    cols = [c for c in weights.columns if c in opens.columns]
    held = weights.loc[path.index, cols].astype(float)
    exposures = path["exposure"].to_numpy(dtype=float)
    gross_arr = path["gross_return"].to_numpy(dtype=float)
    cost_arr = path["cost"].to_numpy(dtype=float)
    net_arr = path["net_return"].to_numpy(dtype=float)
    dates = path.index

    records: list[dict] = []
    start_idx: int | None = None
    for i, exp in enumerate(exposures):
        if exp > 0 and start_idx is None:
            start_idx = i
        elif exp == 0 and start_idx is not None:
            last_active = i - 1
            records.append(
                {
                    "entry_date": dates[start_idx],
                    "exit_date": dates[i],
                    "initial_weights": {c: float(held.iloc[start_idx][c]) for c in cols},
                    "final_weights": {c: float(held.iloc[last_active][c]) for c in cols},
                    "holding_sessions": int(last_active - start_idx + 1),
                    "gross_pnl": float(np.prod(1.0 + gross_arr[start_idx : i + 1]) - 1.0),
                    "transaction_cost": float(np.sum(cost_arr[start_idx : i + 1])),
                    "net_pnl": float(np.prod(1.0 + net_arr[start_idx : i + 1]) - 1.0),
                    "exit_reason": "normal_exit",
                }
            )
            start_idx = None

    if start_idx is not None:
        last_active = len(exposures) - 1
        records.append(
            {
                "entry_date": dates[start_idx],
                "exit_date": dates[last_active],
                "initial_weights": {c: float(held.iloc[start_idx][c]) for c in cols},
                "final_weights": {c: float(held.iloc[last_active][c]) for c in cols},
                "holding_sessions": int(last_active - start_idx + 1),
                "gross_pnl": float(np.prod(1.0 + gross_arr[start_idx : last_active + 1]) - 1.0),
                "transaction_cost": float(np.sum(cost_arr[start_idx : last_active + 1])),
                "net_pnl": float(np.prod(1.0 + net_arr[start_idx : last_active + 1]) - 1.0),
                "exit_reason": "terminal_liquidation",
            }
        )

    return pd.DataFrame(records, columns=LEDGER_COLUMNS)


def count_portfolio_events(
    weights: pd.DataFrame,
    path: pd.DataFrame,
    signal_triggers: pd.Series | None = None,
    accepted_signals: pd.Series | None = None,
    sleeve_weights: list[pd.DataFrame] | None = None,
    ledger: pd.DataFrame | None = None,
) -> dict[str, int]:
    """Separate signal triggers, entries, direction flips, rebalances, episodes, and ticker executions."""
    cols = [c for c in weights.columns]
    held = weights.loc[path.index, cols].astype(float)
    prev = held.shift(1, fill_value=0.0)
    trades = held - prev

    exp = path["exposure"] > 0
    prev_exp = exp.shift(1, fill_value=False)
    active_cont = exp & prev_exp

    changed_any = (trades.abs() > 1e-12).any(axis=1)
    flipped_any = ((held * prev) < -1e-12).any(axis=1)
    direction_changes = int((active_cont & flipped_any).sum())
    rebalances = int((active_cont & changed_any & ~flipped_any).sum())

    ticker_execs = int((trades.abs() > 1e-12).sum().sum())
    if len(held) and (held.iloc[-1].abs() > 1e-12).any():
        ticker_execs += int((held.iloc[-1].abs() > 1e-12).sum())

    if ledger is None:
        ledger = build_trade_ledger(weights, pd.DataFrame(1.0, index=weights.index, columns=cols), path=path)

    sleeve_entries = 0
    if sleeve_weights:
        for sw in sleeve_weights:
            sw_held = sw.reindex(path.index).fillna(0.0).abs().sum(axis=1) > 0
            sleeve_entries += int((sw_held & ~sw_held.shift(1, fill_value=False)).sum())

    n_triggers = int(signal_triggers.reindex(path.index).fillna(False).astype(bool).sum()) if signal_triggers is not None else int(path["entry_from_flat"].sum())
    n_accepted = int(accepted_signals.reindex(path.index).fillna(False).astype(bool).sum()) if accepted_signals is not None else int(path["entry_from_flat"].sum())

    return {
        "signal_triggers": n_triggers,
        "accepted_signals": n_accepted,
        "entries_from_flat": int(path["entry_from_flat"].sum()),
        "direction_changes": direction_changes,
        "sleeve_entries": sleeve_entries,
        "rebalances": rebalances,
        "completed_episodes": int(len(ledger)),
        "ticker_executions": ticker_execs,
    }
