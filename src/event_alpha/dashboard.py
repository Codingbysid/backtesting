"""Interactive Plotly research dashboard for Event Alpha Engine (2016-2026)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots


def generate_event_alpha_dashboard(
    combined_daily: pd.DataFrame,
    sleeve_dailies: dict[str, pd.DataFrame],
    weekly_df: pd.DataFrame,
    comparison_df: pd.DataFrame,
    frozen_eval_start: str = "2025-01-01",
    out_html: Path = Path("outputs/event_alpha/event_alpha_dashboard.html"),
) -> Path:
    fig = make_subplots(
        rows=3,
        cols=2,
        specs=[
            [{"type": "xy"}, {"type": "xy"}],
            [{"type": "xy"}, {"type": "xy"}],
            [{"type": "table", "colspan": 2}, None],
        ],
        subplot_titles=(
            "Equity Curve ($1 Start, Next-Open Net Return)",
            "Underwater Drawdown (%)",
            "Overlapping Gross Exposure (%) & Active Slots",
            "Weekly Funded Trade Distribution",
            "Sleeve, Cost & Validation Summary",
        ),
        vertical_spacing=0.10,
        row_heights=[0.36, 0.30, 0.34],
    )

    # Equity curves
    eq_comb = (1.0 + combined_daily["net_ret"]).cumprod()
    dd_comb = (eq_comb / eq_comb.cummax() - 1.0) * 100.0
    fig.add_trace(
        go.Scatter(x=eq_comb.index, y=eq_comb.values, name="Combined Portfolio", line=dict(color="#111827", width=2.4)),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(x=dd_comb.index, y=dd_comb.values, name="Combined DD%", line=dict(color="#dc2626", width=1.6), showlegend=False),
        row=1,
        col=2,
    )

    palette = ["#2563eb", "#059669", "#d97706", "#7c3aed"]
    for idx_s, (s_name, sdf) in enumerate(sleeve_dailies.items()):
        c = palette[idx_s % len(palette)]
        eq_s = (1.0 + sdf["net_ret"]).cumprod()
        fig.add_trace(
            go.Scatter(x=eq_s.index, y=eq_s.values, name=s_name, line=dict(color=c, width=1.6, dash="dot")),
            row=1,
            col=1,
        )

    # Vertical dashed line marking frozen final evaluation window
    fig.add_vline(x=frozen_eval_start, line_width=1.4, line_dash="dash", line_color="#6b7280", row=1, col=1)
    fig.add_vline(x=frozen_eval_start, line_width=1.4, line_dash="dash", line_color="#6b7280", row=1, col=2)

    # Exposure & slots
    fig.add_trace(
        go.Scatter(
            x=combined_daily.index,
            y=combined_daily["gross_exposure"] * 100.0,
            name="Gross Exposure %",
            line=dict(color="#2563eb", width=1.3),
        ),
        row=2,
        col=1,
    )

    # Weekly entry count histogram
    if not weekly_df.empty:
        fig.add_trace(
            go.Bar(
                x=pd.to_datetime(weekly_df["week_start"]),
                y=weekly_df["total_entries"],
                name="Weekly Trades",
                marker_color="#059669",
            ),
            row=2,
            col=2,
        )

    if not comparison_df.empty:
        fig.add_trace(
            go.Table(
                header=dict(
                    values=list(comparison_df.columns),
                    fill_color="#111827",
                    font=dict(color="white", size=11),
                    align="left",
                ),
                cells=dict(
                    values=[comparison_df[c].tolist() for c in comparison_df.columns],
                    fill_color="#f9fafb",
                    font=dict(color="#111827", size=10),
                    align="left",
                ),
            ),
            row=3,
            col=1,
        )

    fig.update_layout(
        title="Event Alpha Engine — 2016-2026 Multi-Sleeve Overlapping Portfolio Research Dashboard",
        height=980,
        template="plotly_white",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )
    out_html.parent.mkdir(parents=True, exist_ok=True)
    fig.write_html(str(out_html), include_plotlyjs="cdn")
    return out_html
