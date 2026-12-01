"""Interactive 4-panel Plotly HTML Tearsheet Generator."""

import os
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from src.backtest.diagnostics import DSRReport
from src.config import BacktestConfig


class TearsheetGenerator:
    """Generates a self-contained 4-panel interactive HTML backtest tearsheet."""

    def __init__(self, config: BacktestConfig):
        self.cfg = config

    def generate(
        self,
        results: Dict[str, Any],
        strategy_name: str = "Strategy",
        dsr_report: Optional[DSRReport] = None,
        output_path: str = "outputs/tearsheet.html",
        auto_open: bool = False,
    ) -> str:
        """Build and save the 4-panel Plotly HTML report and return its resolved path."""
        out_dir = os.path.dirname(output_path)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)

        net_ret: pd.Series = results["net_returns"].dropna()
        bench_ret: pd.Series = results["benchmark_returns"].reindex(net_ret.index).fillna(0.0)
        weights: pd.DataFrame = results["weights"].reindex(net_ret.index).fillna(0.0)
        perm_sharpes = np.asarray(results.get("perm_sharpes", []), dtype=float)

        strat_eq = (1.0 + net_ret).cumprod()
        bench_eq = (1.0 + bench_ret).cumprod()
        strat_dd = ((strat_eq - strat_eq.cummax()) / strat_eq.cummax()) * 100.0
        bench_dd = ((bench_eq - bench_eq.cummax()) / bench_eq.cummax()) * 100.0

        net_exposure = weights.sum(axis=1)
        gross_exposure = weights.abs().sum(axis=1)

        split_idx = min(max(int(len(net_ret) * self.cfg.oos_split_ratio), 1), len(net_ret) - 1)
        oos_split_date = net_ret.index[split_idx]
        actual_sharpe = float(results["full_metrics"]["Sharpe"])
        mc_pval = float(results.get("mc_pvalue", np.nan))

        fig = make_subplots(
            rows=4,
            cols=1,
            shared_xaxes=False,
            vertical_spacing=0.065,
            row_heights=[0.33, 0.22, 0.21, 0.24],
            subplot_titles=(
                f"1. Cumulative Growth of $1.00 — {strategy_name} vs. {bench_ret.name}",
                "2. Portfolio Exposure (Net & Gross Weights)",
                "3. Underwater Drawdown (%)",
                f"4. Monte Carlo Permutation Test ({len(perm_sharpes):,} Shuffled Trials)",
            ),
        )

        # Panel 1: Equity Curve
        fig.add_trace(
            go.Scatter(
                x=strat_eq.index,
                y=strat_eq.values,
                name=f"{strategy_name} (Net)",
                mode="lines",
                line=dict(color="#0F172A", width=2.4),
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=bench_eq.index,
                y=bench_eq.values,
                name=f"Benchmark ({bench_ret.name})",
                mode="lines",
                line=dict(color="#64748B", width=1.7, dash="dot"),
            ),
            row=1,
            col=1,
        )

        # Panel 2: Net & Gross Exposure
        fig.add_trace(
            go.Scatter(
                x=gross_exposure.index,
                y=gross_exposure.values,
                name="Gross Exposure",
                mode="lines",
                line=dict(color="#94A3B8", width=1.4, dash="dash"),
            ),
            row=2,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=net_exposure.index,
                y=net_exposure.values,
                name="Net Exposure",
                mode="lines",
                fill="tozeroy",
                fillcolor="rgba(37, 99, 235, 0.14)",
                line=dict(color="#2563EB", width=2.0),
            ),
            row=2,
            col=1,
        )

        # Panel 3: Drawdowns
        fig.add_trace(
            go.Scatter(
                x=strat_dd.index,
                y=strat_dd.values,
                name="Strategy Drawdown (%)",
                mode="lines",
                fill="tozeroy",
                fillcolor="rgba(239, 68, 68, 0.20)",
                line=dict(color="#DC2626", width=1.6),
            ),
            row=3,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=bench_dd.index,
                y=bench_dd.values,
                name=f"{bench_ret.name} Drawdown (%)",
                mode="lines",
                line=dict(color="#64748B", width=1.3, dash="dot"),
            ),
            row=3,
            col=1,
        )

        # Panel 4: Monte Carlo Permutation Histogram
        if len(perm_sharpes) > 0:
            fig.add_trace(
                go.Histogram(
                    x=perm_sharpes,
                    nbinsx=40,
                    name="Null Permutation Sharpes",
                    marker=dict(
                        color="rgba(100, 116, 139, 0.55)",
                        line=dict(color="#475569", width=0.8),
                    ),
                ),
                row=4,
                col=1,
            )
            p95_sharpe = float(np.percentile(perm_sharpes, 95))
            fig.add_vline(
                x=p95_sharpe,
                line_dash="dot",
                line_color="#F59E0B",
                line_width=1.6,
                annotation_text=f"95th Pct Null ({p95_sharpe:.2f})",
                annotation_position="top left",
                row=4,
                col=1,
            )

        fig.add_vline(
            x=actual_sharpe,
            line_dash="dash",
            line_color="#10B981" if (np.isfinite(mc_pval) and mc_pval <= 0.05) else "#EF4444",
            line_width=2.4,
            annotation_text=(
                f"Actual Sharpe: {actual_sharpe:.2f} (p={mc_pval:.3f})"
                if np.isfinite(mc_pval)
                else f"Actual Sharpe: {actual_sharpe:.2f}"
            ),
            annotation_position="top right",
            row=4,
            col=1,
        )

        for r_idx in (1, 2, 3):
            fig.add_vline(
                x=oos_split_date,
                line_dash="dash",
                line_color="#7C3AED",
                line_width=1.5,
                row=r_idx,
                col=1,
            )

        full_m = results["full_metrics"]
        is_m = results["is_metrics"]
        oos_m = results["oos_metrics"]
        bench_m = results["bench_metrics"]
        parts = [
            f"Full Sharpe: <b>{full_m['Sharpe']:.2f}</b> (Bench: {bench_m['Sharpe']:.2f})",
            f"IS Sharpe: <b>{is_m['Sharpe']:.2f}</b>",
            f"OOS Sharpe: <b>{oos_m['Sharpe']:.2f}</b>",
            f"CAGR: <b>{full_m['CAGR']:.1f}%</b>",
            f"Max DD: <b>{full_m['Max_DD']:.1f}%</b>",
        ]
        if np.isfinite(mc_pval):
            parts.append(f"MC p-val: <b>{mc_pval:.3f}</b>")
        if dsr_report is not None:
            parts.append(f"DSR: <b>{dsr_report.deflated_sharpe_ratio:.3f}</b>")

        fig.update_layout(
            title=dict(
                text=(
                    f"<b>{strategy_name} — Quantitative Backtest Tearsheet</b><br>"
                    f"<span style='font-size:12px; color:#475569;'>{' &nbsp;|&nbsp; '.join(parts)}</span>"
                ),
                x=0.02,
                y=0.985,
            ),
            template="plotly_white",
            height=1300,
            hovermode="x unified",
            margin=dict(t=110, b=50, l=65, r=35),
            legend=dict(
                orientation="h",
                yanchor="bottom",
                y=1.015,
                xanchor="right",
                x=1.0,
                font=dict(size=11),
            ),
        )

        fig.update_xaxes(matches="x", row=2, col=1)
        fig.update_xaxes(matches="x", row=3, col=1)
        fig.update_xaxes(title_text="Annualized Sharpe Ratio", row=4, col=1)
        fig.update_yaxes(title_text="Wealth ($)", row=1, col=1)
        fig.update_yaxes(title_text="Weight", row=2, col=1)
        fig.update_yaxes(title_text="Drawdown (%)", row=3, col=1)
        fig.update_yaxes(title_text="Frequency", row=4, col=1)

        fig.write_html(
            output_path, include_plotlyjs="cdn", full_html=True, auto_open=auto_open
        )
        return os.path.abspath(output_path)
