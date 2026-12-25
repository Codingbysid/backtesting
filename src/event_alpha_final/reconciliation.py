"""NAV reconciliation and incremental historical parity."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from src.event_alpha_v81.inputs import cost_map, load_research_inputs
from src.event_alpha_v9.run import build_specs, simulate
from src.event_alpha_final.account import PaperAccount, combination_target
from src.event_alpha_final.config import OUT_DIR


def reconcile_nav(cash, equity_value, etf_value, reported_nav, tol=0.01):
    implied = float(cash) + float(equity_value) + float(etf_value)
    gap = float(reported_nav) - implied
    return {"implied": implied, "reported": float(reported_nav), "gap": gap, "reconciled": abs(gap) <= tol}


def replay_incremental(inputs, spec, book=None):
    calendar = inputs["calendar"]
    opens = inputs["opens"]
    equity_weights = inputs["equity_weights"]
    etf_targets = inputs["etf_targets"]
    allocation = spec["allocation"]
    tickers = list(equity_weights.columns) + list(inputs["etf_names"])
    costs = cost_map(inputs["used"], inputs["etf_names"], 1.0)
    account = PaperAccount(tickers, costs, initial_nav=100_000.0)
    n_eq = len(equity_weights.columns)
    prev = np.zeros(len(tickers))
    rows = []
    holdings = []
    n = len(calendar)
    px_frame = opens[tickers]
    for i, dt in enumerate(calendar):
        px = px_frame.loc[dt].to_numpy(dtype=float)
        nav_start = account.cash if i == 0 else account.nav(px)
        target = combination_target(
            equity_weights.loc[dt].to_numpy(dtype=float),
            etf_targets.loc[dt].to_numpy(dtype=float),
            float(allocation.loc[dt, "equity"]),
            float(allocation.loc[dt, "defensive"]),
        )
        fees = 0.0
        traded = np.abs(target - prev).sum() > 1e-12 or i == 0
        if traded:
            fees = account.rebalance(dt, px, target)
            prev = target
        marked = account.shares * np.where(np.isfinite(px), px, 0.0)
        cash_after = account.cash
        interest = 0.0
        if i < n - 1:
            interest = account.accrue_interest(float(inputs["known_rates"].loc[dt]), dt, calendar[i + 1], haircut=0.005)
            nav_end = account.nav(px_frame.iloc[i + 1].to_numpy(dtype=float))
        else:
            nav_end = account.nav(px)
        rows.append(
            {
                "date": dt,
                "nav_start": nav_start,
                "nav": nav_end,
                "cash": cash_after,
                "fees": fees,
                "interest": interest,
                "net_ret": nav_end / nav_start - 1.0 if nav_start else 0.0,
                "equity_value": float(marked[:n_eq].sum()),
                "etf_value": float(marked[n_eq:].sum()),
            }
        )
        holdings.append(marked)
    daily = pd.DataFrame(rows).set_index("date")
    holding_frame = pd.DataFrame(holdings, index=calendar, columns=tickers)
    return {"daily": daily, "holdings": holding_frame, "account": account, "fees": float(daily["fees"].sum()), "interest": float(daily["interest"].sum())}


def compare_parity(canonical, incremental, skip_last=True):
    left = canonical["daily"]
    right = incremental["daily"]
    idx = left.index[:-1] if skip_last else left.index.intersection(right.index)
    diffs = []

    def add(name, a, b, tol):
        gap = float(np.nanmax(np.abs(np.asarray(a, dtype=float) - np.asarray(b, dtype=float)))) if len(idx) else 0.0
        diffs.append({"check": name, "max_abs_diff": gap, "tolerance": tol, "passed": gap <= tol})

    add("nav", left.loc[idx, "nav"], right.loc[idx, "nav"], 0.01)
    add("cash", left.loc[idx, "cash"], right.loc[idx, "cash"], 0.01)
    add("fees", left.loc[idx, "fees"], right.loc[idx, "fees"], 0.01)
    add("interest", left.loc[idx, "interest"], right.loc[idx, "interest"], 0.01)
    add("net_ret", left.loc[idx, "net_ret"], right.loc[idx, "net_ret"], 1e-8)
    hold_gap = float((canonical["holdings"].loc[idx] - incremental["holdings"].loc[idx]).abs().max().max())
    diffs.append({"check": "holdings", "max_abs_diff": hold_gap, "tolerance": 0.01, "passed": hold_gap <= 0.01})
    window = idx[-252:] if len(idx) >= 252 else idx
    diffs.append({"check": "window_sessions", "max_abs_diff": float(len(window)), "tolerance": 252, "passed": len(window) >= 252})
    return pd.DataFrame(diffs)


def run_parity():
    inputs = load_research_inputs(date_added=False)
    spec = build_specs(inputs)["V9_0"]
    canonical = simulate(inputs, spec, multiplier=1.0, delay=0, cash=True, haircut=0.005)
    incremental = replay_incremental(inputs, spec, canonical)
    checks = compare_parity(canonical, incremental, skip_last=True)
    status = "PASS" if bool(checks["passed"].all()) else "RECONCILIATION_FAILED"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    checks.to_csv(OUT_DIR / "parity_checks.csv", index=False)
    return {"status": status, "checks": checks, "canonical": canonical, "incremental": incremental}


def write_parity_report(result, path=None):
    path = Path(path) if path else Path("reports/event_alpha_final/INCREMENTAL_PARITY.md")
    lines = [
        "# Incremental parity versus canonical V9_0",
        "",
        f"Status: **{result['status']}**",
        "",
        "The canonical terminal liquidation is excluded from ongoing-book comparisons.",
        "Parity uses a disposable replay and does not write to the forward paper account.",
        "",
        "| Check | Max abs diff | Tolerance | Pass |",
        "|---|---:|---:|---|",
    ]
    for row in result["checks"].itertuples(index=False):
        lines.append(f"| {row.check} | {row.max_abs_diff} | {row.tolerance} | {row.passed} |")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
