"""Self-contained V9 dashboard from canonical computed results."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots


def _nav(returns: pd.Series) -> pd.Series:
    return 100_000.0 * (1.0 + returns).cumprod()


def write_dashboard(path: Path, daily: pd.DataFrame, comparison: pd.DataFrame, ledgers: dict, cash_audit: pd.DataFrame, bootstrap: pd.DataFrame, attribution: pd.DataFrame):
    books = [column for column in daily.columns if column.startswith("V9_")]
    fig = make_subplots(
        rows=4,
        cols=2,
        subplot_titles=(
            "NAV from $100,000",
            "Underwater drawdown",
            "Physical cash and legacy proxy",
            "Equity and ETF exposure",
            "Rolling net Sharpe",
            "Sharpe versus CAGR",
            "CAGR versus maximum drawdown",
            "Annual returns",
        ),
        specs=[[{}, {}], [{}, {}], [{}, {}], [{}, {}]],
    )
    for book in books:
        nav = _nav(daily[book])
        fig.add_trace(go.Scatter(x=nav.index, y=nav, name=book, legendgroup=book), row=1, col=1)
        peak = nav.cummax()
        fig.add_trace(go.Scatter(x=nav.index, y=nav / peak - 1.0, name=book, legendgroup=book, showlegend=False), row=1, col=2)
        roll = daily[book].rolling(252).mean() / daily[book].rolling(252).std() * (252 ** 0.5)
        fig.add_trace(go.Scatter(x=roll.index, y=roll, name=book, legendgroup=book, showlegend=False), row=3, col=1)
    if cash_audit is not None and not cash_audit.empty:
        fig.add_trace(go.Scatter(x=cash_audit.index, y=cash_audit["physical_cash"], name="physical cash"), row=2, col=1)
        fig.add_trace(go.Scatter(x=cash_audit.index, y=cash_audit["legacy_proxy"], name="legacy proxy"), row=2, col=1)
        fig.add_trace(go.Scatter(x=cash_audit.index, y=cash_audit["equity_exposure"], name="equity exposure"), row=2, col=2)
        fig.add_trace(go.Scatter(x=cash_audit.index, y=cash_audit["defensive_exposure"], name="ETF exposure"), row=2, col=2)
    scored = comparison.dropna(subset=["net_sharpe"])
    fig.add_trace(
        go.Scatter(x=scored["session_cagr"], y=scored["net_sharpe"], mode="markers+text", text=scored["book"], name="Sharpe vs CAGR"),
        row=3,
        col=2,
    )
    fig.add_trace(
        go.Scatter(x=scored["max_drawdown"], y=scored["session_cagr"], mode="markers+text", text=scored["book"], name="CAGR vs drawdown"),
        row=4,
        col=1,
    )
    annual = []
    for book in books:
        yearly = (1.0 + daily[book]).groupby(daily.index.year).prod() - 1.0
        annual.append(go.Bar(x=yearly.index.astype(str), y=yearly, name=book))
    for trace in annual:
        fig.add_trace(trace, row=4, col=2)

    fig.update_layout(height=1800, title="Event Alpha V9 physical-capital research", barmode="group")
    fig.update_xaxes(title_text="Session CAGR", row=3, col=2)
    fig.update_yaxes(title_text="Net Sharpe", row=3, col=2)
    fig.update_xaxes(title_text="Maximum drawdown", row=4, col=1)
    fig.update_yaxes(title_text="Session CAGR", row=4, col=1)

    heat = make_subplots(rows=1, cols=2, subplot_titles=("Monthly returns, V9_0", "Monthly returns, V9_1"))
    for col, book in enumerate(["V9_0", "V9_1"], start=1):
        if book not in daily:
            continue
        monthly = (1.0 + daily[book]).groupby(daily.index.to_period("M")).prod() - 1.0
        frame = monthly.to_frame("ret")
        frame["year"] = frame.index.year
        frame["month"] = frame.index.month
        pivot = frame.pivot(index="year", columns="month", values="ret")
        heat.add_trace(go.Heatmap(z=pivot.values, x=list(pivot.columns), y=list(pivot.index), colorbar={"title": book}), row=1, col=col)

    extras = []
    if bootstrap is not None and not bootstrap.empty:
        boot_fig = go.Figure()
        subset = bootstrap.loc[bootstrap["metric"].eq("sharpe") & bootstrap["block"].eq(20)]
        boot_fig.add_trace(go.Bar(x=subset["book"] + " vs " + subset["benchmark"], y=subset["observed_difference"], name="Sharpe difference"))
        boot_fig.update_layout(title="Paired Sharpe differences, 20-session blocks", yaxis_title="Sharpe difference")
        extras.append(boot_fig.to_html(full_html=False, include_plotlyjs=False))
    if attribution is not None and not attribution.empty:
        attr_fig = go.Figure()
        attr_fig.add_trace(go.Bar(x=attribution["book"], y=attribution["equity_net"], name="Equity net"))
        attr_fig.add_trace(go.Bar(x=attribution["book"], y=attribution["etf_net"], name="ETF net"))
        attr_fig.add_trace(go.Bar(x=attribution["book"], y=attribution["interest"], name="Cash interest"))
        attr_fig.update_layout(title="Gross and net return attribution", barmode="group", yaxis_title="Dollars")
        extras.append(attr_fig.to_html(full_html=False, include_plotlyjs=False))

    score_rows = scored[["book", "net_sharpe", "excess_sharpe", "session_cagr", "max_drawdown", "entries_per_week", "gate_verdict"]].copy()
    table = score_rows.to_html(index=False, float_format=lambda value: f"{value:.4f}")
    freq = ""
    if "V9_0" in ledgers and ledgers["V9_0"] is not None and not ledgers["V9_0"].empty:
        counts = ledgers["V9_0"].groupby(pd.to_datetime(ledgers["V9_0"]["execution_date"]).dt.to_period("W-SUN")).size()
        freq_fig = go.Figure(go.Histogram(x=counts, name="V9_0 weekly entries"))
        freq_fig.update_layout(title="V9_0 funded equity entries per ISO week", xaxis_title="Entries", yaxis_title="Weeks")
        freq = freq_fig.to_html(full_html=False, include_plotlyjs=False)

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Event Alpha V9 dashboard</title>
</head>
<body>
<h1>Event Alpha V9 physical-capital dashboard</h1>
<p>Canonical cash-inclusive research results. No book is promoted or deployed.</p>
{fig.to_html(full_html=False, include_plotlyjs=True)}
{heat.to_html(full_html=False, include_plotlyjs=False)}
{''.join(extras)}
{freq}
<h2>Performance gate scorecard</h2>
{table}
<p>Source: outputs/event_v9 canonical run. Evaluation calendar 2016-01-04 through 2026-12-14.</p>
</body></html>
"""
    path.write_text(html)
    path.with_suffix(".json").write_text(json.dumps({"books": books, "rows": int(len(daily))}))
