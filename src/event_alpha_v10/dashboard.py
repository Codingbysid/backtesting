"""Interactive self-contained Plotly dashboard rebuilt strictly from saved V10 outputs."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots


def build_dashboard(data_dir: Path, out_html: Path) -> Path:
    """Build reports/event_v10/dashboard.html strictly from saved canonical run artifacts."""
    comp = pd.read_csv(data_dir / "comparison.csv")
    daily = pd.read_parquet(data_dir / "daily_returns.parquet")
    daily.index = pd.to_datetime(daily.index)
    ev_study = pd.read_csv(data_dir / "event_study.csv") if (data_dir / "event_study.csv").is_file() else pd.DataFrame()
    quintiles = pd.read_csv(data_dir / "quintiles.csv") if (data_dir / "quintiles.csv").is_file() else pd.DataFrame()
    ic_df = pd.read_csv(data_dir / "ic.csv") if (data_dir / "ic.csv").is_file() else pd.DataFrame()
    corr_df = pd.read_csv(data_dir / "corr_matrix.csv", index_col=0) if (data_dir / "corr_matrix.csv").is_file() else pd.DataFrame()
    cov_df = pd.read_csv(data_dir / "financial_coverage.csv") if (data_dir / "financial_coverage.csv").is_file() else pd.DataFrame()
    snaps_p = data_dir.parent / "pit_snapshots.parquet"
    snaps = pd.read_parquet(snaps_p) if snaps_p.is_file() else pd.DataFrame()
    boot_df = pd.read_csv(data_dir / "bootstrap.csv") if (data_dir / "bootstrap.csv").is_file() else pd.DataFrame()

    # Validate subplot types explicitly before rendering
    fig1 = make_subplots(
        rows=3,
        cols=2,
        specs=[[{}, {}], [{}, {}], [{}, {}]],
        subplot_titles=(
            "Portfolio NAV from $100,000",
            "Underwater Drawdowns (%)",
            "Rolling 252d Net Sharpe",
            "Sharpe vs Session CAGR",
            "CAGR vs Max Drawdown",
            "Execution Cost Sensitivity (1.0x / 1.5x / 2.0x)",
        ),
        vertical_spacing=0.10,
    )
    key_books = [b for b in ["V10_0", "V10_1", "V10_2", "V10_3", "V10_4", "V10_5", "V10_6", "V10_7", "V10_8", "V10_12", "V10_13"] if b in daily.columns]
    for b in key_books:
        r = daily[b].fillna(0.0)
        nav = 100_000.0 * (1.0 + r).cumprod()
        dd = (nav / nav.cummax() - 1.0) * 100.0
        roll_sr = r.rolling(252).mean() / r.rolling(252).std(ddof=1) * np.sqrt(252.0)
        fig1.add_trace(go.Scatter(x=nav.index, y=nav.values, name=b, legendgroup=b), row=1, col=1)
        fig1.add_trace(go.Scatter(x=dd.index, y=dd.values, name=b, legendgroup=b, showlegend=False), row=1, col=2)
        fig1.add_trace(go.Scatter(x=roll_sr.index, y=roll_sr.values, name=b, legendgroup=b, showlegend=False), row=2, col=1)

    fig1.add_trace(
        go.Scatter(x=comp["session_cagr"] * 100.0, y=comp["net_sharpe"], mode="markers+text", text=comp["book"], textposition="top center", name="Books"),
        row=2,
        col=2,
    )
    fig1.add_hline(y=1.50, line_dash="dash", line_color="green", row=2, col=2)
    fig1.add_vline(x=10.0, line_dash="dash", line_color="green", row=2, col=2)

    fig1.add_trace(
        go.Scatter(x=comp["max_drawdown"] * 100.0, y=comp["session_cagr"] * 100.0, mode="markers+text", text=comp["book"], textposition="top center", showlegend=False),
        row=3,
        col=1,
    )
    fig1.add_vline(x=-15.0, line_dash="dash", line_color="red", row=3, col=1)

    fig1.add_trace(go.Bar(x=comp["book"], y=comp["net_sharpe"], name="1.0x"), row=3, col=2)
    fig1.add_trace(go.Bar(x=comp["book"], y=comp["stress_1_5x_sr"], name="1.5x"), row=3, col=2)
    fig1.add_trace(go.Bar(x=comp["book"], y=comp["stress_2_0x_sr"], name="2.0x"), row=3, col=2)
    fig1.update_layout(height=1280, title="Event Alpha V10 — Fundamental Alpha & Physical Capital Research", template="plotly_white", barmode="group")

    # Fundamental diagnostics figure
    fig2 = make_subplots(
        rows=2,
        cols=2,
        specs=[[{}, {}], [{}, {}]],
        subplot_titles=(
            "Primary-Horizon Quintile Net Returns (bps)",
            "Rank IC (Spearman, net) by Signal & Horizon",
            "Daily Return Correlation Matrix",
            "Capital Utilization & Physical Cash",
        ),
    )
    if not quintiles.empty and "is_primary" in quintiles.columns:
        qp = quintiles.loc[(quintiles["is_primary"] == True) & quintiles["quintile"].isin(["Q1", "Q2", "Q3", "Q4", "Q5"])]
        for sl, grp in qp.groupby("sleeve"):
            fig2.add_trace(go.Bar(x=grp["quintile"], y=grp["net_mean_bps"], name=sl), row=1, col=1)
    if not ic_df.empty:
        for sl, grp in ic_df.groupby("sleeve"):
            fig2.add_trace(go.Scatter(x=grp["horizon"], y=grp["rank_ic_net"], mode="lines+markers", name=f"{sl} IC"), row=1, col=2)
    if not corr_df.empty:
        fig2.add_trace(
            go.Heatmap(
                z=corr_df.to_numpy(dtype=float),
                x=list(corr_df.columns),
                y=list(corr_df.index),
                colorscale="RdBu",
                zmin=-1,
                zmax=1,
                text=np.round(corr_df.to_numpy(dtype=float), 2),
                texttemplate="%{text}",
            ),
            row=2,
            col=1,
        )
    fig2.add_trace(go.Bar(x=comp["book"], y=comp["avg_equity_exposure"] * 100.0, name="Equity %"), row=2, col=2)
    fig2.add_trace(go.Bar(x=comp["book"], y=comp["avg_etf_exposure"] * 100.0, name="ETF %"), row=2, col=2)
    fig2.add_trace(go.Bar(x=comp["book"], y=comp["avg_physical_cash"] * 100.0, name="Cash %"), row=2, col=2)
    fig2.update_layout(height=850, template="plotly_white", barmode="stack")

    extra_blocks = []
    if not snaps.empty and "statement_age_days" in snaps.columns:
        lag_fig = go.Figure(go.Histogram(x=snaps["statement_age_days"].clip(0, 200), nbinsx=40, name="Filing lag (days)"))
        lag_fig.update_layout(title="SEC Filing Lag Distribution (decision_date - period_end, days)", xaxis_title="Days", yaxis_title="Filing Vintages", template="plotly_white", height=360)
        extra_blocks.append(lag_fig.to_html(full_html=False, include_plotlyjs=False))

    if not boot_df.empty:
        b20 = boot_df.loc[(boot_df["block"] == 20) & (boot_df["metric"] == "sharpe")]
        if not b20.empty:
            bf = go.Figure()
            bf.add_trace(
                go.Bar(
                    x=b20["book"] + " vs " + b20["benchmark"],
                    y=b20["observed_difference"],
                    error_y=dict(
                        type="data",
                        symmetric=False,
                        array=(b20["ci_high"] - b20["observed_difference"]).to_numpy(),
                        arrayminus=(b20["observed_difference"] - b20["ci_low"]).to_numpy(),
                    ),
                    name="Sharpe Diff (95% CI, 20d block)",
                )
            )
            bf.add_hline(y=0.0, line_dash="dash", line_color="gray")
            bf.update_layout(title="Paired Bootstrap Sharpe Differences vs Matching Benchmark", template="plotly_white", height=380)
            extra_blocks.append(bf.to_html(full_html=False, include_plotlyjs=False))

    score_cols = ["book", "data_quality", "funded_equity_events", "entries_per_week", "net_sharpe", "excess_sharpe", "session_cagr", "max_drawdown", "stress_1_5x_sr", "gate_verdict", "strict_pass"]
    table_html = comp[[c for c in score_cols if c in comp.columns]].to_html(index=False, float_format=lambda v: f"{v:.4f}")

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Event Alpha V10 Dashboard</title>
<style>body{{font-family:-apple-system,BlinkMacSystemFont,sans-serif;margin:24px;color:#0f172a;}} table{{border-collapse:collapse;width:100%;font-size:12px;}} th,td{{border:1px solid #cbd5e1;padding:6px;text-align:right;}} th{{background:#f1f5f9;}}</style>
</head>
<body>
<h1>Event Alpha V10 — Fundamental Financial Alpha Dashboard</h1>
<p><strong>Retrospective research only.</strong> MSU WRDS excluded. Yahoo Finance OHLCV &amp; Wikipedia constituent caches are <code>RESEARCH_ONLY</code>. SEC EDGAR &amp; U.S. Treasury are public-domain.</p>
{fig1.to_html(full_html=False, include_plotlyjs=True)}
{fig2.to_html(full_html=False, include_plotlyjs=False)}
{''.join(extra_blocks)}
<h2>Performance Gate Scorecard</h2>
{table_html}
<p>Coverage summary: {len(cov_df)} issuers normalized, {len(snaps)} filing vintages.</p>
</body></html>
"""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html, encoding="utf-8")
    out_html.with_suffix(".json").write_text(json.dumps({"books": list(comp["book"]), "rows": int(len(daily))}), encoding="utf-8")
    return out_html
