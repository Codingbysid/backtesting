"""Compact local operational monitoring summary for Event Alpha V9.0 Final."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from src.event_alpha_final.health import collect_alerts


def build_daily_operational_summary(snapshot: dict[str, Any], out_path: Path | None = None) -> dict[str, Any]:
    """Build compact local monitoring payload (no emails, webhooks, or external notifications)."""
    metrics = snapshot.get("metrics") or {}
    health = snapshot.get("health") or {}
    nav_hist = snapshot.get("nav_history")
    equity_exp = 0.0
    defensive_exp = 0.0
    trading_fees = 0.0
    cash_interest = 0.0
    daily_return = 0.0
    cum_return = 0.0

    if isinstance(nav_hist, pd.DataFrame) and not nav_hist.empty:
        last = nav_hist.iloc[-1]
        closing = float(last.get("closing_nav", snapshot.get("nav", 100000.0)))
        if closing > 0:
            equity_exp = float(last.get("equity_value", 0.0)) / closing
            defensive_exp = float(last.get("etf_value", 0.0)) / closing
        daily_return = float(last.get("net_return", 0.0))
        cum_return = closing / 100000.0 - 1.0
        if "fees" in nav_hist.columns:
            trading_fees = float(nav_hist["fees"].sum())
        if "interest" in nav_hist.columns:
            cash_interest = float(nav_hist["interest"].sum())

    summary_alerts = collect_alerts({
        "current_drawdown": metrics.get("current_drawdown", 0.0),
        "gross_exposure": equity_exp + defensive_exp,
        "cash": snapshot.get("cash", 0.0),
        "config_mismatch": any(a.get("code") == "CONFIG_HASH" for a in (snapshot.get("alerts") or [])),
        "unreconciled_nav": health.get("reconciliation") not in {"OK", "WAITING_FOR_MARKET", None},
    })
    if not health.get("last_price_session"):
        summary_alerts.append({"level": "HIGH_RISK_REVIEW", "code": "MISSING_MARKET_DATA", "detail": True})

    sharpe = metrics.get("net_sharpe")
    payload = {
        "Date": health.get("last_price_session"),
        "NAV": round(float(snapshot.get("nav", 100000.0)), 2),
        "Daily return": round(daily_return, 6),
        "Cumulative return": round(cum_return, 6),
        "Cash": round(float(snapshot.get("cash", 100000.0)), 2),
        "Equity exposure": round(equity_exp, 6),
        "Defensive exposure": round(defensive_exp, 6),
        "Open positions": int(snapshot.get("open_positions", len(snapshot.get("positions") or []))),
        "New orders": int(snapshot.get("pending_order_count", len(snapshot.get("pending_orders") or []))),
        "Filled orders": len(snapshot.get("recent_fills") or []),
        "Trading fees": round(trading_fees, 4),
        "Cash interest": round(cash_interest, 4),
        "Current drawdown": round(float(metrics.get("current_drawdown", 0.0)), 6),
        "Forward Sharpe": sharpe if sharpe is not None else "INSUFFICIENT_HISTORY",
        "Last successful run": health.get("last_run"),
        "Next expected run": health.get("next_run", "16:35 America/New_York on XNYS sessions"),
        "Data health": {
            "price_status": health.get("price_status"),
            "rate_status": health.get("rate_status"),
            "sec_status": health.get("sec_status"),
            "reconciliation": health.get("reconciliation"),
        },
        "Alerts": summary_alerts,
    }
    if out_path is not None:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return payload
