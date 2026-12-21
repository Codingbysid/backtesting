"""Reports and a dashboard fed only by canonical result tables."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots


def write_dashboard(path: Path, daily: pd.DataFrame, comparison: pd.DataFrame, capital: pd.DataFrame, bootstrap: pd.DataFrame) -> None:
    nav = 100_000.0 * (1.0 + daily).cumprod()
    fig = make_subplots(
        rows=4,
        cols=2,
        subplot_titles=(
            "NAV",
            "Drawdown",
            "Rolling 12-month Sharpe",
            "Cash weight",
            "Gross exposure",
            "Allocation",
            "Cumulative costs",
            "Gate scorecard",
        ),
        specs=[[{}, {}], [{}, {}], [{}, {}], [{}, {"type": "table"}]],
    )
    for col in daily.columns:
        fig.add_trace(go.Scatter(x=nav.index, y=nav[col], name=col, mode="lines"), row=1, col=1)
        peak = nav[col].cummax().clip(lower=100_000.0)
        fig.add_trace(go.Scatter(x=nav.index, y=nav[col] / peak - 1.0, name=f"{col} dd", showlegend=False), row=1, col=2)
        roll = daily[col].rolling(252).apply(lambda x: np.sqrt(252) * x.mean() / x.std(ddof=1) if x.std(ddof=1) > 0 else np.nan, raw=False)
        fig.add_trace(go.Scatter(x=roll.index, y=roll, name=f"{col} r12", showlegend=False), row=2, col=1)
    if not capital.empty:
        fig.add_trace(go.Scatter(x=capital.index, y=capital["cash_weight"], name="cash"), row=2, col=2)
        fig.add_trace(go.Scatter(x=capital.index, y=capital["gross_exposure"], name="gross"), row=3, col=1)
        if "equity_weight" in capital:
            fig.add_trace(go.Scatter(x=capital.index, y=capital["equity_weight"], name="equity alloc"), row=3, col=2)
            fig.add_trace(go.Scatter(x=capital.index, y=capital["etf_weight"], name="etf alloc"), row=3, col=2)
        if "cum_cost" in capital:
            fig.add_trace(go.Scatter(x=capital.index, y=capital["cum_cost"], name="cum cost"), row=4, col=1)
    fig.add_trace(
        go.Table(
            header=dict(values=list(comparison.columns[:8])),
            cells=dict(values=[comparison[c].astype(str).tolist() for c in comparison.columns[:8]]),
        ),
        row=4,
        col=2,
    )
    fig.update_layout(height=1400, title="Event Alpha V7.1 accounting dashboard", template="plotly_white")
    path.write_text(fig.to_html(include_plotlyjs="cdn", full_html=True), encoding="utf-8")


def consistency_check(comparison: pd.DataFrame, daily: pd.DataFrame) -> None:
    from src.event_alpha_v71.validation import performance_metrics

    for book in comparison["book"]:
        if book not in daily.columns:
            raise ValueError(f"Dashboard series missing {book}")
        metrics = performance_metrics(daily[book])
        row = comparison.set_index("book").loc[book]
        if abs(float(row["net_sharpe"]) - metrics["net_sharpe"]) > 1e-10:
            raise ValueError(f"Sharpe mismatch for {book}")
        if abs(float(row["cagr"]) - metrics["cagr"]) > 1e-10:
            raise ValueError(f"CAGR mismatch for {book}")
