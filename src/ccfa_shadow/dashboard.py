"""Unified Plotly HTML monitoring dashboard for CCFA Shadow accounts (P4, P6 vs. V1)."""

from __future__ import annotations

from pathlib import Path
import sqlite3

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots


def generate_shadow_dashboard(
    db_map: dict[str, Path],
    comparison_df: pd.DataFrame,
    out_html: Path = Path("outputs/ccfa_shadow/shadow_dashboard.html"),
    mode_label: str = "DISABLED / DRY-RUN PREVIEW",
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
            "Forward NAV ($100,000 Fresh Start)",
            "Drawdown (%)",
            "Gross Exposure (%)",
            "Cumulative Fee + Borrow Drag (bps)",
            "Identical-Date Forward Comparison (P4, P6 vs. V1 Benchmark)",
        ),
        vertical_spacing=0.10,
        row_heights=[0.36, 0.32, 0.32],
    )

    colors = {
        "P4_80_20_basket_rv": "#1f77b4",
        "P6_70_30_mod_rv": "#2ca02c",
        "V1_production": "#7f7f7f",
    }

    for name, db_path in db_map.items():
        if not db_path.exists():
            continue
        with sqlite3.connect(db_path) as conn:
            nav_df = pd.read_sql_query("SELECT * FROM daily_nav ORDER BY date ASC", conn)
        if nav_df.empty:
            continue
        dates = pd.to_datetime(nav_df["date"])
        col = colors.get(name, "#ff7f0e")
        fig.add_trace(
            go.Scatter(x=dates, y=nav_df["nav"], name=name, line=dict(color=col, width=2.2)),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=nav_df["drawdown_pct"] * 100.0,
                name=f"{name} DD",
                line=dict(color=col, width=1.6),
                showlegend=False,
            ),
            row=1,
            col=2,
        )
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=nav_df["gross_exposure"] * 100.0,
                name=f"{name} Gross%",
                line=dict(color=col, width=1.5),
                showlegend=False,
            ),
            row=2,
            col=1,
        )
        cum_cost_bps = nav_df["total_cost_ret"].cumsum() * 10_000.0
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=cum_cost_bps,
                name=f"{name} Cost bps",
                line=dict(color=col, width=1.6),
                showlegend=False,
            ),
            row=2,
            col=2,
        )

    if not comparison_df.empty:
        fig.add_trace(
            go.Table(
                header=dict(
                    values=list(comparison_df.columns),
                    fill_color="#1f2937",
                    font=dict(color="white", size=11),
                    align="left",
                ),
                cells=dict(
                    values=[comparison_df[c].tolist() for c in comparison_df.columns],
                    fill_color="#f9fafb",
                    font=dict(color="#111827", size=11),
                    align="left",
                ),
            ),
            row=3,
            col=1,
        )

    fig.update_layout(
        title=f"CCFA Shadow Monitoring Dashboard [{mode_label}] — No Production / No AWS Changes",
        height=920,
        template="plotly_white",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )
    out_html.parent.mkdir(parents=True, exist_ok=True)
    fig.write_html(str(out_html), include_plotlyjs="cdn")
    return out_html
