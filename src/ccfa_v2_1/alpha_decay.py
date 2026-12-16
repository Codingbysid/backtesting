"""Phase 1 alpha decay study and Phase 3 causal signal quality conditional event studies."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from src.ccfa_v2.config import COST_BPS
from src.ccfa_v2.diagnostics import horizon_book_returns, nonoverlapping_events

FADE_WEIGHTS = {"FRO": 0.50, "STNG": 0.0, "USO": -0.50}
FADE_ROUND_TRIP_COST = 2.0 * (0.50 * COST_BPS["FRO"] + 0.50 * COST_BPS["USO"]) / 10_000.0  # 30 bps

DECAY_EDGES = [1.00, 1.25, 1.50, 1.75, 2.00, 2.50, 3.00, np.inf]
DECAY_LABELS = ["1.00-1.25", "1.25-1.50", "1.50-1.75", "1.75-2.00", "2.00-2.50", "2.50-3.00", ">=3.00"]
DECAY_HORIZONS = (1, 2, 3, 4, 5, 7, 10, 15)


def _block_bootstrap_ci(
    values: np.ndarray,
    block_len: int = 2,
    n_boot: int = 1000,
    seed: int = 42,
) -> tuple[float, float]:
    n = len(values)
    if n < 3:
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    b = min(block_len, n)
    n_blocks = int(np.ceil(n / b))
    means = np.empty(n_boot, dtype=float)
    for k in range(n_boot):
        starts = rng.integers(0, n, size=n_blocks)
        idx = np.concatenate([(np.arange(s, s + b) % n) for s in starts])[:n]
        means[k] = float(np.mean(values[idx]))
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(lo), float(hi)


def _excursions_for_dates(
    opens: pd.DataFrame,
    dates: pd.DatetimeIndex,
    horizon: int,
    weights: dict[str, float],
) -> tuple[pd.Series, pd.Series]:
    """Compute intermediate gross MAE and MFE over [open[t+1], open[t+1+k]] for k=1..horizon."""
    cols = [t for t, w in weights.items() if abs(w) > 0]
    w_vec = np.array([weights[t] for t in cols], dtype=float)
    arr = opens.loc[:, cols].to_numpy(dtype=float)
    sessions = opens.index

    maes: dict[pd.Timestamp, float] = {}
    mfes: dict[pd.Timestamp, float] = {}
    for dt in dates:
        pos = int(sessions.get_loc(dt))
        if pos + horizon + 1 >= len(sessions):
            continue
        entry_open = arr[pos + 1]
        if not np.isfinite(entry_open).all() or (entry_open <= 0).any():
            continue
        window = arr[pos + 2 : pos + 2 + horizon]
        if len(window) < horizon or not np.isfinite(window).all():
            continue
        cum_legs = (window / entry_open) - 1.0
        cum_gross = cum_legs @ w_vec
        maes[dt] = float(np.min(cum_gross))
        mfes[dt] = float(np.max(cum_gross))
    return pd.Series(maes, dtype=float), pd.Series(mfes, dtype=float)


def run_alpha_decay_study(
    scores: pd.DataFrame,
    opens: pd.DataFrame,
    chart_path: Path | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Phase 1: Study headline-fade alpha persistence across news Z bins and horizons.

    Returns (summary_df, yearly_df).
    """
    news_ok = scores["news_ok"].eq(True).fillna(False) if "news_ok" in scores.columns else pd.Series(True, index=scores.index)
    news_z = pd.to_numeric(scores["news_z"], errors="coerce").where(news_ok)
    binned = pd.cut(news_z, bins=DECAY_EDGES, labels=DECAY_LABELS, right=False)

    summary_rows: list[dict] = []
    yearly_rows: list[dict] = []
    prev_mean_net: dict[str, float] = {}

    for horizon in DECAY_HORIZONS:
        gross = horizon_book_returns(opens, FADE_WEIGHTS, horizon)
        net = gross - FADE_ROUND_TRIP_COST
        usable = net.dropna()

        for label in DECAY_LABELS:
            mask = binned.reindex(usable.index) == label
            sample = usable.loc[mask].dropna()
            if sample.empty:
                summary_rows.append(
                    {
                        "news_bin": label,
                        "horizon": horizon,
                        "n_events": 0,
                        "n_nonoverlapping": 0,
                        "cum_gross": np.nan,
                        "cum_net": np.nan,
                        "nonov_mean_net": np.nan,
                        "incremental_net": np.nan,
                        "median_net": np.nan,
                        "hit_rate": np.nan,
                        "mae_net": np.nan,
                        "mfe_net": np.nan,
                        "ci95_low": np.nan,
                        "ci95_high": np.nan,
                        "top1_share": np.nan,
                        "top3_share": np.nan,
                        "mean_net_ex_top1": np.nan,
                        "mean_net_ex_top3": np.nan,
                    }
                )
                continue

            ind_dates = nonoverlapping_events(sample.index, opens.index, horizon)
            ind_sample = sample.loc[ind_dates].dropna()
            ind_vals = ind_sample.to_numpy(dtype=float)

            mae_gross, mfe_gross = _excursions_for_dates(opens, ind_sample.index, horizon, FADE_WEIGHTS)
            mae_net = float((mae_gross - FADE_ROUND_TRIP_COST).mean()) if len(mae_gross) else np.nan
            mfe_net = float((mfe_gross - FADE_ROUND_TRIP_COST).mean()) if len(mfe_gross) else np.nan

            ci_low, ci_high = _block_bootstrap_ci(ind_vals, block_len=2, n_boot=1000, seed=42)
            nonov_mean = float(np.mean(ind_vals)) if len(ind_vals) else np.nan
            inc_net = nonov_mean - prev_mean_net[label] if label in prev_mean_net and np.isfinite(nonov_mean) else nonov_mean
            if np.isfinite(nonov_mean):
                prev_mean_net[label] = nonov_mean

            total_net = float(np.sum(ind_vals))
            desc = np.sort(ind_vals)[::-1]
            top1_share = float(desc[0] / total_net) if len(desc) >= 1 and total_net > 0 else np.nan
            top3_share = float(np.sum(desc[:3]) / total_net) if len(desc) >= 3 and total_net > 0 else np.nan
            ex1 = float(np.mean(desc[1:])) if len(desc) > 1 else np.nan
            ex3 = float(np.mean(desc[3:])) if len(desc) > 3 else np.nan

            summary_rows.append(
                {
                    "news_bin": label,
                    "horizon": horizon,
                    "n_events": int(len(sample)),
                    "n_nonoverlapping": int(len(ind_sample)),
                    "cum_gross": float(sample.mean() + FADE_ROUND_TRIP_COST),
                    "cum_net": float(sample.mean()),
                    "nonov_mean_net": nonov_mean,
                    "incremental_net": inc_net,
                    "median_net": float(ind_sample.median()) if len(ind_sample) else np.nan,
                    "hit_rate": float((ind_sample > 0).mean()) if len(ind_sample) else np.nan,
                    "mae_net": mae_net,
                    "mfe_net": mfe_net,
                    "ci95_low": ci_low,
                    "ci95_high": ci_high,
                    "top1_share": top1_share,
                    "top3_share": top3_share,
                    "mean_net_ex_top1": ex1,
                    "mean_net_ex_top3": ex3,
                }
            )

            if len(ind_sample):
                for yr, grp in ind_sample.groupby(ind_sample.index.year):
                    yearly_rows.append(
                        {
                            "news_bin": label,
                            "horizon": horizon,
                            "year": int(yr),
                            "n_nonoverlapping": int(len(grp)),
                            "mean_net": float(grp.mean()),
                            "hit_rate": float((grp > 0).mean()),
                        }
                    )

    summary_df = pd.DataFrame(summary_rows)
    yearly_df = pd.DataFrame(yearly_rows)

    if chart_path is not None:
        _write_decay_chart(summary_df, chart_path)

    return summary_df, yearly_df


def _write_decay_chart(summary_df: pd.DataFrame, chart_path: Path) -> None:
    chart_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import plotly.graph_objects as go
    except ImportError:
        chart_path.write_text("<p>Plotly is not installed.</p>")
        return

    fig = go.Figure()
    for label in DECAY_LABELS:
        sub = summary_df[summary_df["news_bin"] == label].sort_values("horizon")
        if sub["nonov_mean_net"].notna().any():
            fig.add_trace(
                go.Scatter(
                    x=sub["horizon"],
                    y=sub["nonov_mean_net"] * 100.0,
                    mode="lines+markers",
                    name=f"news_z {label}",
                )
            )
    fig.add_hline(y=0.0, line_dash="dash", line_color="gray")
    fig.update_layout(
        title="CCFA V2.1 Alpha Decay Curve: Non-Overlapping Mean Net Return (%) by News Z Bin",
        xaxis_title="Holding Horizon (Trading Sessions)",
        yaxis_title="Mean Net Return After 30 bps RT Cost (%)",
        template="plotly_white",
    )
    fig.write_html(chart_path, include_plotlyjs="cdn")


def build_causal_signal_quality_features(
    scores: pd.DataFrame,
    closes: pd.DataFrame,
    sector_closes: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """
    Build Phase 3 candidate conditioning features using ONLY information available at close t.
    """
    idx = scores.index
    news_ok = scores["news_ok"].eq(True).fillna(False) if "news_ok" in scores.columns else pd.Series(True, index=idx)
    news_z = pd.to_numeric(scores["news_z"], errors="coerce").where(news_ok)
    buoy_z = pd.to_numeric(scores["buoy_phys_z"], errors="coerce")

    c_fro = pd.to_numeric(closes.reindex(idx)["FRO"], errors="coerce")
    c_uso = pd.to_numeric(closes.reindex(idx)["USO"], errors="coerce")

    out = pd.DataFrame(index=idx)
    out["prior_fro_vs_uso_5d"] = c_fro.pct_change(5) - c_uso.pct_change(5)

    if sector_closes is not None and not sector_closes.empty:
        tanker_cols = [c for c in sector_closes.columns if c != "USO"]
        sec_ret_5d = sector_closes.reindex(idx)[tanker_cols].pct_change(5, fill_method=None).mean(axis=1)
        out["prior_sector_vs_uso_5d"] = sec_ret_5d - c_uso.pct_change(5)
    else:
        c_stng = pd.to_numeric(closes.reindex(idx)["STNG"], errors="coerce")
        out["prior_sector_vs_uso_5d"] = 0.5 * (c_fro.pct_change(5) + c_stng.pct_change(5)) - c_uso.pct_change(5)

    out["news_accel"] = news_z.diff(1).diff(1)
    out["news_buoy_gap"] = news_z - buoy_z

    spread_daily = 0.5 * c_fro.pct_change() - 0.5 * c_uso.pct_change()
    out["trailing_spread_vol_20d"] = spread_daily.rolling(20, min_periods=15).std(ddof=1)
    if "ovx_z" in scores.columns:
        out["ovx_z"] = pd.to_numeric(scores["ovx_z"], errors="coerce")

    log_ratio = np.log(c_fro / c_uso)
    mu = log_ratio.rolling(60, min_periods=40).mean()
    sd = log_ratio.rolling(60, min_periods=40).std(ddof=1)
    out["spread_valuation_z_60d"] = (log_ratio - mu) / sd.replace(0.0, np.nan)
    return out


def _permutation_pvalue(high_vals: np.ndarray, low_vals: np.ndarray, n_perm: int = 1000, seed: int = 17) -> float:
    if len(high_vals) < 3 or len(low_vals) < 3:
        return float("nan")
    obs = abs(float(np.mean(high_vals) - np.mean(low_vals)))
    pooled = np.concatenate([high_vals, low_vals])
    n_h = len(high_vals)
    rng = np.random.default_rng(seed)
    exceed = 0
    for _ in range(n_perm):
        perm = rng.permutation(pooled)
        diff = abs(float(np.mean(perm[:n_h]) - np.mean(perm[n_h:])))
        if diff >= obs - 1e-12:
            exceed += 1
    return float((exceed + 1) / (n_perm + 1))


def run_signal_quality_studies(
    scores: pd.DataFrame,
    opens: pd.DataFrame,
    closes: pd.DataFrame,
    sector_closes: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """
    Phase 3 conditional event studies for each causal feature on news_z >= 1.5 and >= 2.0.
    """
    feats = build_causal_signal_quality_features(scores, closes, sector_closes=sector_closes)
    news_ok = scores["news_ok"].eq(True).fillna(False) if "news_ok" in scores.columns else pd.Series(True, index=scores.index)
    news_z = pd.to_numeric(scores["news_z"], errors="coerce").where(news_ok)
    buoy_ok = pd.to_numeric(scores["buoy_staleness_days"], errors="coerce").between(0, 3) & scores["buoy_phys_z"].notna()

    rows: list[dict] = []
    for threshold in (1.5, 2.0):
        base_dates = scores.index[(news_z >= threshold) & buoy_ok]
        for horizon in (3, 5):
            ind_dates = nonoverlapping_events(base_dates, opens.index, horizon)
            net_ret = (horizon_book_returns(opens, FADE_WEIGHTS, horizon) - FADE_ROUND_TRIP_COST).reindex(ind_dates).dropna()

            for col in feats.columns:
                series = feats[col]
                # Strictly causal expanding median threshold computed before today.
                causal_med = series.shift(1).expanding(min_periods=20).median()
                sub = pd.DataFrame({"ret": net_ret, "feat": series.reindex(net_ret.index), "cut": causal_med.reindex(net_ret.index)}).dropna()
                if len(sub) < 6:
                    rows.append(
                        {
                            "feature": col,
                            "news_thresh": threshold,
                            "horizon": horizon,
                            "n_total": int(len(sub)),
                            "n_high": 0,
                            "n_low": 0,
                            "mean_net_high": np.nan,
                            "mean_net_low": np.nan,
                            "spread_high_minus_low": np.nan,
                            "spearman_rho": np.nan,
                            "perm_p_value": np.nan,
                            "verdict": "INSUFFICIENT_DATA",
                        }
                    )
                    continue

                high = sub[sub["feat"] >= sub["cut"]]["ret"].to_numpy(dtype=float)
                low = sub[sub["feat"] < sub["cut"]]["ret"].to_numpy(dtype=float)
                rho, _ = spearmanr(sub["feat"], sub["ret"])
                pval = _permutation_pvalue(high, low, n_perm=1000, seed=17)
                spread = float(np.mean(high) - np.mean(low)) if len(high) and len(low) else np.nan
                verdict = "KEEP_CANDIDATE" if (np.isfinite(pval) and pval < 0.10 and np.isfinite(spread) and abs(spread) >= 0.0050) else "REJECT"
                rows.append(
                    {
                        "feature": col,
                        "news_thresh": threshold,
                        "horizon": horizon,
                        "n_total": int(len(sub)),
                        "n_high": int(len(high)),
                        "n_low": int(len(low)),
                        "mean_net_high": float(np.mean(high)) if len(high) else np.nan,
                        "mean_net_low": float(np.mean(low)) if len(low) else np.nan,
                        "spread_high_minus_low": spread,
                        "spearman_rho": float(rho) if np.isfinite(rho) else np.nan,
                        "perm_p_value": pval,
                        "verdict": verdict,
                    }
                )

    return pd.DataFrame(rows)
