"""Trade and sleeve attribution. Combined expectancy is not copied from a sleeve."""

from __future__ import annotations

import numpy as np
import pandas as pd


def trade_attribution(ledger: pd.DataFrame) -> dict:
    required = ["initial_notional", "net_pnl", "entry_nav", "capital_days"]
    missing = set(required) - set(ledger.columns)
    if missing:
        raise ValueError(f"Missing fields: {missing}")
    if ledger.empty:
        return {
            "expectancy_bps": float("nan"),
            "mean_nav_contribution_bps": float("nan"),
            "win_rate": float("nan"),
            "total_net_pnl": 0.0,
            "capital_days": 0.0,
            "return_on_average_capital": float("nan"),
            "pnl_per_capital_day": float("nan"),
        }
    if (ledger["initial_notional"] <= 0).any():
        raise ValueError("Invalid initial notional")
    if (ledger["entry_nav"] <= 0).any():
        raise ValueError("Invalid entry NAV")
    result = ledger.copy()
    result["return_on_entry_notional"] = result["net_pnl"] / result["initial_notional"]
    result["portfolio_contribution"] = result["net_pnl"] / result["entry_nav"]
    capital_days = float(result["capital_days"].sum())
    total_pnl = float(result["net_pnl"].sum())
    avg_deployed = capital_days / max(len(result), 1)
    return {
        "expectancy_bps": float(result["return_on_entry_notional"].mean() * 10_000),
        "mean_nav_contribution_bps": float(result["portfolio_contribution"].mean() * 10_000),
        "win_rate": float(result["net_pnl"].gt(0).mean()),
        "total_net_pnl": total_pnl,
        "capital_days": capital_days,
        "return_on_average_capital": float(total_pnl / result["initial_notional"].mean()) if len(result) else float("nan"),
        "pnl_per_capital_day": float(total_pnl / capital_days) if capital_days else float("nan"),
        "average_deployed_capital": float(avg_deployed),
    }


def etf_episodes(trades: pd.DataFrame) -> pd.DataFrame:
    """An ETF episode runs from the first positive holding until holdings return to zero."""
    if trades is None or trades.empty:
        return pd.DataFrame()
    episodes = []
    open_ep = {}
    for row in trades.sort_values(["date", "ticker"]).itertuples(index=False):
        ticker = row.ticker
        if row.shares_before <= 1e-12 and row.shares_after > 1e-12:
            open_ep[ticker] = {
                "ticker": ticker,
                "entry_date": row.date,
                "entry_notional": abs(row.signed_notional),
                "fees": row.fee,
                "pnl_proxy": -row.fee,
            }
        elif ticker in open_ep:
            open_ep[ticker]["fees"] += row.fee
            if row.shares_after <= 1e-12:
                ep = open_ep.pop(ticker)
                ep["exit_date"] = row.date
                episodes.append(ep)
    return pd.DataFrame(episodes)


def reconcile_pnl(parts: dict[str, float], total: float, tol: float = 1e-6) -> dict:
    explained = float(sum(parts.values()))
    gap = float(total - explained)
    return {"explained": explained, "total": float(total), "gap": gap, "reconciled": abs(gap) <= tol}
