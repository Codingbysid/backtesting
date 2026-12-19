"""Event Alpha V4 runner: orthogonal event families, causal features, and OOS regularized ranking.

Reads strictly from cached OHLCV and SEC Form 4 parquet files.
Does NOT modify production V1, CCFA P4/P6, shadow DBs, AWS, or reports/event_alpha_v3/.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from scipy.stats import spearmanr
from sklearn.metrics import brier_score_loss, roc_auc_score

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from event_next.run import books
from src.event_alpha.config import SECTOR_TO_ETF, TICKER_TO_SECTOR, EventAlphaConfig
from src.event_alpha.data_loader import fetch_or_load_event_ohlcv
from src.event_alpha.frequency import compute_weekly_distribution, in_target, weeks
from src.event_alpha.portfolio import simulate_overlapping_events
from src.event_alpha.risk import LotPlan, capm, precompute_beta, precompute_vol, replay_lots
from src.event_alpha.sec_form4 import load_or_build_form4_purchases
from src.event_alpha.signals import EventCandidate
from src.event_alpha.validation import block_bootstrap_sharpe, deflated_sharpe_ratio
from src.event_alpha_v4 import (
    build_oos_ranked_events,
    generate_s1_insider_60d,
    generate_s2_pead_gap_events,
    generate_s2_sector_20d,
    generate_s4_mom_pullback_events,
)

REPORT_DIR = ROOT / "reports" / "event_alpha_v4"
OUT_DIR = ROOT / "outputs" / "event_alpha_v4"
CACHE_DIR = ROOT / "outputs" / "event_alpha"

SEC_MATCHED_END = "2026-03-20"
CUMULATIVE_TRIALS_PRIOR = 16 + 2 + 11  # Phases 1-3 prior trials (29)


def _sharpe(series: pd.Series | np.ndarray) -> float:
    arr = np.asarray(series, dtype=float)
    arr = arr[np.isfinite(arr)]
    if len(arr) < 2:
        return 0.0
    sd = float(np.std(arr, ddof=1))
    return float(np.mean(arr) / sd * np.sqrt(252.0)) if sd > 1e-12 else 0.0


def _max_dd(series: pd.Series) -> float:
    r = series.dropna().astype(float)
    if r.empty:
        return 0.0
    nav = (1.0 + r).cumprod()
    peak = nav.cummax()
    return float((nav / peak - 1.0).min())


def _cagr(series: pd.Series) -> float:
    r = series.dropna().astype(float)
    if len(r) < 2:
        return 0.0
    nav_end = float((1.0 + r).prod())
    years = max(len(r) / 252.0, 1e-9)
    return float(nav_end ** (1.0 / years) - 1.0) if nav_end > 0.0 else -1.0


def _plans(trades: pd.DataFrame, calendar: pd.DatetimeIndex) -> list[LotPlan]:
    if trades.empty:
        return []
    pos = {pd.Timestamp(d): i for i, d in enumerate(calendar)}
    out: list[LotPlan] = []
    for row in trades.itertuples(index=False):
        e_dt = pd.Timestamp(row.entry_date)
        x_dt = pd.Timestamp(row.exit_date)
        if e_dt not in pos or x_dt not in pos:
            continue
        out.append(
            LotPlan(
                trade_id=str(row.trade_id),
                sleeve=str(row.sleeve),
                ticker=str(row.ticker),
                sector=str(row.sector),
                entry_idx=pos[e_dt],
                exit_idx=pos[x_dt],
                base_weight=float(row.weight),
            )
        )
    return out


def _drought(counts: np.ndarray) -> int:
    best = cur = 0
    for v in counts:
        if v == 0:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return int(best)


def _weekly_summary(trades_df: pd.DataFrame, calendar: pd.DatetimeIndex) -> dict[str, Any]:
    dist = compute_weekly_distribution(trades_df, calendar)
    counts = dist["total_entries"].to_numpy(dtype=int)
    n_weeks = len(counts)
    n_entries = int(counts.sum())
    return {
        "n_weeks": n_weeks,
        "n_entries": n_entries,
        "trades_per_week": float(n_entries / max(n_weeks, 1)),
        "frequency_pass": bool(in_target(n_entries, n_weeks)),
        "zero_week_share": float((counts == 0).mean()) if n_weeks else 0.0,
        "band_share": float(((counts >= 2) & (counts <= 3)).mean()) if n_weeks else 0.0,
        "max_week": int(counts.max()) if n_weeks else 0,
        "max_zero_drought": _drought(counts),
        "dist_df": dist,
    }


def _paired_bootstrap_sr_diff(
    sr_a: pd.Series,
    sr_b: pd.Series,
    block: int = 20,
    draws: int = 2000,
    seed: int = 42,
) -> dict[str, float]:
    pair = pd.concat([sr_a.rename("a"), sr_b.rename("b")], axis=1).dropna()
    if len(pair) < block * 2:
        return {"diff": 0.0, "ci95_low": 0.0, "ci95_high": 0.0, "prob_gt_zero": 0.0}
    a = pair["a"].to_numpy(dtype=float)
    b = pair["b"].to_numpy(dtype=float)
    n = len(a)
    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(n / block))
    diffs = np.empty(draws, dtype=float)
    for k in range(draws):
        starts = rng.integers(0, n, size=n_blocks)
        idx = np.concatenate([(s + np.arange(block)) % n for s in starts])[:n]
        sa = _sharpe(a[idx])
        sb = _sharpe(b[idx])
        diffs[k] = sa - sb
    obs = _sharpe(a) - _sharpe(b)
    return {
        "diff": round(float(obs), 4),
        "ci95_low": round(float(np.percentile(diffs, 2.5)), 4),
        "ci95_high": round(float(np.percentile(diffs, 97.5)), 4),
        "prob_gt_zero": round(float(np.mean(diffs > 0.0)), 4),
    }


def _wf_folds_table(
    net: pd.Series,
    train_bars: int = 504,
    step_bars: int = 126,
    embargo_bars: int = 5,
    frozen_start: str = "2025-01-01",
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    start = train_bars + embargo_bars
    fold_id = 0
    while start + 40 < len(net):
        end = min(start + step_bars, len(net))
        chunk = net.iloc[start:end]
        fold_id += 1
        period_lbl = "PRE_FROZEN" if chunk.index[0] < pd.Timestamp(frozen_start) else "FROZEN_2025_2026"
        rows.append(
            {
                "fold_id": fold_id,
                "period": period_lbl,
                "start": str(chunk.index[0].date()),
                "end": str(chunk.index[-1].date()),
                "n_bars": int(len(chunk)),
                "net_sharpe": round(_sharpe(chunk), 4),
                "ret_pct": round(float(((1.0 + chunk).prod() - 1.0) * 100.0), 2),
                "max_dd_pct": round(_max_dd(chunk) * 100.0, 2),
            }
        )
        start += step_bars
    return pd.DataFrame(rows)


def _ex_best_5_sharpe(daily: pd.DataFrame, pieces: list[tuple], contributions: dict[str, float]) -> float:
    if not contributions or not pieces:
        return _sharpe(daily["net_ret"])
    drop = set(sorted(contributions, key=contributions.get, reverse=True)[:5])
    net = daily["net_ret"].copy()
    for dt, tid, _tk, _sec, _sl, piece in pieces:
        if tid in drop and dt in net.index:
            net.loc[dt] = net.loc[dt] - piece
    return _sharpe(net)


def _ex_best_year_sharpe(net: pd.Series) -> tuple[float, int]:
    if net.empty:
        return 0.0, 0
    yr_ret = net.groupby(net.index.year).apply(lambda s: float((1.0 + s).prod() - 1.0))
    best_yr = int(yr_ret.idxmax())
    return _sharpe(net[net.index.year != best_yr]), best_yr


def _fast_matched_random_benchmark(
    entry_counts_per_day: np.ndarray,
    hold_bars: int,
    eligible: pd.DataFrame,
    opens: pd.DataFrame,
    one_way_cost: float,
    vol_target: float | None,
    n_draws: int = 200,
    seed: int = 42,
    start_idx: int = 0,
) -> dict[str, float]:
    """Fast vectorized matched random-entry benchmark with identical daily entry schedule & vol target."""
    eq_cols = list(eligible.columns)
    op_arr = opens[eq_cols].to_numpy(dtype=float)
    elig_arr = eligible.to_numpy(dtype=bool)
    n_bars, n_eq = op_arr.shape
    open_ret = np.zeros((n_bars, n_eq), dtype=float)
    denom = op_arr[:-1]
    numer = op_arr[1:]
    good = np.isfinite(denom) & (denom > 0.0) & np.isfinite(numer) & (numer > 0.0)
    open_ret[:-1] = np.where(good, numer / denom - 1.0, 0.0)

    # Precompute eligible indices per day
    elig_idx_by_day = [np.where(elig_arr[t])[0] for t in range(n_bars)]
    active_days = np.where(entry_counts_per_day > 0)[0]
    active_days = active_days[(active_days >= start_idx) & (active_days < n_bars - 1)]

    if len(active_days) == 0:
        return {"draws": 0, "median_sr": 0.0, "mean_sr": 0.0, "p95_sr": 0.0}

    rng = np.random.default_rng(seed)
    lot_w = 1.0 / 12.0
    srs = np.empty(n_draws, dtype=float)
    hold = max(int(round(hold_bars)), 1)

    for d in range(n_draws):
        gross_bar = np.zeros(n_bars, dtype=float)
        cost_bar = np.zeros(n_bars, dtype=float)
        active_w = np.zeros(n_bars, dtype=float)

        # Track scheduled entries; cap daily active exposure softly at 1.00 like engine
        for t in active_days:
            k_need = int(entry_counts_per_day[t])
            pool = elig_idx_by_day[t]
            if len(pool) == 0:
                continue
            k_take = min(k_need, len(pool))
            picks = rng.choice(pool, size=k_take, replace=False)
            ex_t = min(t + hold, n_bars - 1)
            # Enforce <= 1.00 gross exposure cap approximately per lot
            for j in picks:
                room = 1.0 - active_w[t]
                if room < lot_w * 0.5:
                    break
                w = min(lot_w, room)
                active_w[t:ex_t] += w
                gross_bar[t:ex_t] += w * open_ret[t:ex_t, j]
                cost_bar[t] += w * one_way_cost
                cost_bar[ex_t] += w * one_way_cost

        if vol_target is not None:
            scaled = np.empty(n_bars, dtype=float)
            s_prev = 1.0
            for t in range(n_bars):
                if t >= 8:
                    win = gross_bar[max(0, t - 20) : t]
                    vol = float(np.std(win, ddof=1) * np.sqrt(252.0))
                    sc = min(1.0, vol_target / vol) if vol > 1e-8 else 1.0
                else:
                    sc = 1.0
                scaled[t] = gross_bar[t] * sc - cost_bar[t] * max(sc, 0.5 * s_prev)
                s_prev = sc
            net_d = scaled[start_idx:]
        else:
            net_d = (gross_bar - cost_bar)[start_idx:]

        srs[d] = _sharpe(net_d)

    return {
        "draws": int(n_draws),
        "median_sr": round(float(np.median(srs)), 4),
        "mean_sr": round(float(np.mean(srs)), 4),
        "p95_sr": round(float(np.percentile(srs, 95)), 4),
        "_raw_srs": srs,
    }


def _run_replay_bundle(
    name: str,
    events: list[EventCandidate],
    opens: pd.DataFrame,
    close_ret: pd.DataFrame,
    spy_open_ret: pd.Series,
    sector_ret: pd.DataFrame,
    cfg: EventAlphaConfig,
    vol_table: pd.DataFrame,
    beta_table: pd.DataFrame,
    mode: str = "control",
    vol_target: float | None = None,
    delay_bars: int = 0,
    cost_multiplier: float = 1.0,
) -> dict[str, Any]:
    sim = simulate_overlapping_events(
        events,
        opens,
        cfg,
        cost_multiplier=cost_multiplier,
        delay_bars=delay_bars,
    )
    plans = _plans(sim["trades"], opens.index)
    rep = replay_lots(
        plans,
        opens,
        close_ret,
        spy_open_ret,
        sector_ret,
        mode=mode,
        cfg=cfg,
        cost_multiplier=cost_multiplier,
        vol_target=vol_target,
        vol_table=vol_table,
        beta_table=beta_table,
    )
    return {"name": name, "sim": sim, "replay": rep, "plans": plans}


def _sleeve_attribution(
    rep: dict[str, Any],
    calendar: pd.DatetimeIndex,
    spy_open_ret: pd.Series,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    pieces = rep["pieces"]
    if not pieces:
        return pd.DataFrame(), pd.DataFrame()
    df_p = pd.DataFrame(pieces, columns=["date", "trade_id", "ticker", "sector", "sleeve", "pnl"])
    daily_sleeve = df_p.pivot_table(index="date", columns="sleeve", values="pnl", aggfunc="sum").reindex(calendar).fillna(0.0)
    rows = []
    for sl in daily_sleeve.columns:
        s = daily_sleeve[sl]
        tr_ids = df_p.loc[df_p["sleeve"] == sl, "trade_id"].nunique()
        cm = capm(s, spy_open_ret.reindex(s.index))
        rows.append(
            {
                "sleeve": sl,
                "n_trades": int(tr_ids),
                "total_gross_pnl_pct": round(float(s.sum() * 100.0), 2),
                "daily_sharpe_gross": round(_sharpe(s), 4),
                "spy_beta": round(float(cm["beta"]), 4) if np.isfinite(cm["beta"]) else np.nan,
                "alpha_ann_pct": round(float(cm["alpha_ann"] * 100.0), 2),
                "active_days_pct": round(float((s != 0.0).mean() * 100.0), 2),
            }
        )
    corr = daily_sleeve.corr()
    return pd.DataFrame(rows), corr


def _build_dashboard(
    curves: dict[str, pd.Series],
    spy_nav: pd.Series,
    comp_df: pd.DataFrame,
    sleeve_corr: pd.DataFrame,
    weekly_counts: dict[str, pd.Series],
    out_path: Path,
) -> None:
    fig = make_subplots(
        rows=2,
        cols=2,
        subplot_titles=(
            "Equity Curves ($1 Invested, Net of Costs)",
            "Underwater Drawdowns (%)",
            "Cost Stress: Net Sharpe at 1.0x / 1.5x / 2.0x (15 bps/side base)",
            "Tri-Sleeve Daily Return Correlation (V4_D)",
        ),
        vertical_spacing=0.14,
        horizontal_spacing=0.10,
    )

    palette = {
        "V4_0_anchor_v3c8": "#6b7280",
        "V4_A_s1_60d_s2_pead_raw": "#0ea5e9",
        "V4_B_s4_mom_pullback_raw": "#8b5cf6",
        "V4_C_tri_sleeve_raw": "#f59e0b",
        "V4_D_tri_sleeve_vt8": "#10b981",
        "V4_E_tri_sleeve_vt10": "#059669",
        "V4_F_tri_sleeve_invvol_vt8": "#14b8a6",
        "V4_G_regml_vt8": "#ef4444",
    }

    for name, s in curves.items():
        nav = (1.0 + s.fillna(0.0)).cumprod()
        dd = (nav / nav.cummax() - 1.0) * 100.0
        w = 2.6 if name in ("V4_D_tri_sleeve_vt8", "V4_0_anchor_v3c8", "V4_G_regml_vt8") else 1.5
        fig.add_trace(
            go.Scatter(x=nav.index, y=nav.values, name=name, line=dict(color=palette.get(name, "#334155"), width=w)),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=dd.index,
                y=dd.values,
                name=f"{name} DD",
                showlegend=False,
                line=dict(color=palette.get(name, "#334155"), width=w),
            ),
            row=1,
            col=2,
        )

    fig.add_trace(
        go.Scatter(x=spy_nav.index, y=spy_nav.values, name="SPY (buy & hold)", line=dict(color="#111827", width=1.4, dash="dot")),
        row=1,
        col=1,
    )
    fig.add_hline(y=-12.0, line_dash="dash", line_color="#dc2626", annotation_text="-12% DD gate", row=1, col=2)

    short_names = [n.replace("_tri_sleeve", "").replace("V4_", "") for n in comp_df["strategy"]]
    for mult, col_name, color in (
        ("1.0x", "net_sharpe", "#0f766e"),
        ("1.5x", "sr_1_5x", "#f59e0b"),
        ("2.0x", "sr_2_0x", "#ef4444"),
    ):
        fig.add_trace(
            go.Bar(x=short_names, y=comp_df[col_name], name=f"SR {mult}", marker_color=color),
            row=2,
            col=1,
        )
    fig.add_hline(y=1.40, line_dash="dash", line_color="#16a34a", annotation_text="1.40 SR gate", row=2, col=1)

    if not sleeve_corr.empty:
        fig.add_trace(
            go.Heatmap(
                z=sleeve_corr.to_numpy(dtype=float),
                x=list(sleeve_corr.columns),
                y=list(sleeve_corr.index),
                colorscale="RdBu",
                zmin=-1,
                zmax=1,
                text=np.round(sleeve_corr.to_numpy(dtype=float), 2),
                texttemplate="%{text}",
                showscale=True,
            ),
            row=2,
            col=2,
        )

    fig.update_layout(
        title="Event Alpha V4 — Orthogonal Event Families, Vol Targeting & Purged OOS ML Ranking (Retrospective)",
        template="plotly_white",
        height=920,
        barmode="group",
        legend=dict(orientation="h", yanchor="bottom", y=-0.16, xanchor="center", x=0.5),
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.write_html(str(out_path), include_plotlyjs="cdn")


def main() -> None:
    t0 = time.time()
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    cfg = EventAlphaConfig()
    ohlcv_path = CACHE_DIR / "ohlcv_2016_2026.parquet"
    f4_path = CACHE_DIR / "sec_form4_purchases_2016_2026.parquet"
    if not ohlcv_path.is_file() or not f4_path.is_file():
        raise SystemExit("Missing cached Event Alpha parquet files. No download performed.")

    panels, _ = fetch_or_load_event_ohlcv(cfg, cache_path=ohlcv_path)
    purchases, _ = load_or_build_form4_purchases(cfg, panels["open"].index, cache_path=f4_path)

    opens = panels["open"]
    closes = panels["close"]
    eligible = panels["eligible"]
    cal = opens.index
    close_ret = closes.pct_change(fill_method=None)
    vol_table = precompute_vol(close_ret)
    beta_table = precompute_beta(close_ret)
    spy_open_ret = (opens["SPY"].shift(-1) / opens["SPY"] - 1.0).fillna(0.0)
    sector_ret = close_ret[list(SECTOR_TO_ETF.values())].rename(columns={v: k for k, v in SECTOR_TO_ETF.items()})

    # 1. Generate frozen anchor & V4 candidate event lists
    v2_sector_events = books(panels, purchases)["sector"]
    s1_60d = generate_s1_insider_60d(purchases, eligible, hold_bars=60)
    s2_pead_20d = generate_s2_pead_gap_events(panels, hold_bars=20)
    s4_pullback_20d = generate_s4_mom_pullback_events(panels, hold_bars=20)
    s2_sector_20d = generate_s2_sector_20d(panels, hold_bars=20)

    print(
        f"Event counts: V2_sector={len(v2_sector_events)}, S1_60d={len(s1_60d)}, "
        f"S2_pead_20d={len(s2_pead_20d)}, S4_mom_pullback_20d={len(s4_pullback_20d)}, "
        f"S2_sector_20d={len(s2_sector_20d)}"
    )

    tri_events = sorted(
        s1_60d + s2_pead_20d + s4_pullback_20d,
        key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve),
    )
    ml_pool = sorted(
        s1_60d + s2_sector_20d + s4_pullback_20d,
        key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve),
    )

    # 2. Build strictly OOS expanding purged walk-forward ML ranked events
    ml_admitted, ml_audit, ml_diag = build_oos_ranked_events(
        ml_pool,
        panels,
        purchases,
        cfg,
        min_train_bars=504,
        step_bars=126,
        embargo_bars=5,
        cost_rt=2.0 * cfg.one_way_cost_bps / 10_000.0,
        frozen_start=cfg.frozen_eval_start,
        return_diagnostics=True,
    )
    post_warmup_start = ml_diag["folds"][0]["test_start"] if ml_diag["folds"] else "2018-04-01"
    print(f"ML pool={len(ml_pool)} -> admitted={len(ml_admitted)} (post-warmup start {post_warmup_start})")

    # 3. Pre-registered 8 strategies
    specs: list[tuple[str, list[EventCandidate], str, float | None, float]] = [
        ("V4_0_anchor_v3c8", v2_sector_events, "control", 0.08, 12.0),
        ("V4_A_s1_60d_s2_pead_raw", sorted(s1_60d + s2_pead_20d, key=lambda e: (e.signal_date, -e.score, e.ticker)), "control", None, 26.0),
        ("V4_B_s4_mom_pullback_raw", s4_pullback_20d, "control", None, 20.0),
        ("V4_C_tri_sleeve_raw", tri_events, "control", None, 24.0),
        ("V4_D_tri_sleeve_vt8", tri_events, "control", 0.08, 24.0),
        ("V4_E_tri_sleeve_vt10", tri_events, "control", 0.10, 24.0),
        ("V4_F_tri_sleeve_invvol_vt8", tri_events, "inv_vol", 0.08, 24.0),
        ("V4_G_regml_vt8", ml_admitted, "control", 0.08, 24.0),
    ]

    bundles: dict[str, dict[str, Any]] = {}
    rows: list[dict[str, Any]] = []
    wf_sections: list[str] = []
    curves: dict[str, pd.Series] = {}
    weekly_counts: dict[str, pd.Series] = {}

    anchor_net: pd.Series | None = None
    rand_cache: dict[tuple[str, int, float | None, int], dict[str, float]] = {}

    for name, ev_list, mode, vt, _approx_hold in specs:
        bundle = _run_replay_bundle(
            name, ev_list, opens, close_ret, spy_open_ret, sector_ret, cfg, vol_table, beta_table, mode=mode, vol_target=vt
        )
        bundles[name] = bundle
        sim = bundle["sim"]
        rep = bundle["replay"]
        daily = rep["daily"]
        net = daily["net_ret"]
        trades = sim["trades"]
        curves[name] = net

        if name == "V4_0_anchor_v3c8":
            anchor_net = net
            # Verify reconciliation against 4cf89ac V3-C vol target 8%
            a_sr = _sharpe(net)
            a_dd = _max_dd(net)
            print(f"[RECON] V4_0_anchor_v3c8: SR={a_sr:.4f} (target 0.8713), DD={a_dd*100:.2f}% (target -9.19%)")
            assert abs(a_sr - 0.8713) < 0.005, f"Anchor Sharpe mismatch: {a_sr}"
            assert abs(a_dd - (-0.0919)) < 0.002, f"Anchor DD mismatch: {a_dd}"

        # Sub-period masks
        pre_mask = net.index < pd.Timestamp(cfg.frozen_eval_start)
        froz_mask = net.index >= pd.Timestamp(cfg.frozen_eval_start)
        sec_mask = net.index <= pd.Timestamp(SEC_MATCHED_END)
        pw_mask = net.index >= pd.Timestamp(post_warmup_start)

        # Weekly ISO frequency (full calendar, or post-warmup for V4_G)
        if name == "V4_G_regml_vt8":
            w_cal = cal[cal >= pd.Timestamp(post_warmup_start)]
            w_tr = trades[pd.to_datetime(trades["entry_date"]) >= pd.Timestamp(post_warmup_start)] if not trades.empty else trades
        else:
            w_cal = cal
            w_tr = trades
        ws = _weekly_summary(w_tr, w_cal)
        weekly_counts[name] = ws["dist_df"]["total_entries"]

        # Cost stress (1.5x, 2.0x) and +1d execution delay
        rep_15 = _run_replay_bundle(
            name, ev_list, opens, close_ret, spy_open_ret, sector_ret, cfg, vol_table, beta_table,
            mode=mode, vol_target=vt, cost_multiplier=1.5,
        )["replay"]
        rep_20 = _run_replay_bundle(
            name, ev_list, opens, close_ret, spy_open_ret, sector_ret, cfg, vol_table, beta_table,
            mode=mode, vol_target=vt, cost_multiplier=2.0,
        )["replay"]
        rep_d1 = _run_replay_bundle(
            name, ev_list, opens, close_ret, spy_open_ret, sector_ret, cfg, vol_table, beta_table,
            mode=mode, vol_target=vt, delay_bars=1,
        )["replay"]

        # Walk-forward folds
        wf_df = _wf_folds_table(net, train_bars=504, step_bars=126, embargo_bars=5, frozen_start=cfg.frozen_eval_start)
        wf_pos_all = float((wf_df["net_sharpe"] > 0).mean()) if not wf_df.empty else 0.0
        wf_pre = wf_df[wf_df["period"] == "PRE_FROZEN"]
        wf_pos_pre = float((wf_pre["net_sharpe"] > 0).mean()) if not wf_pre.empty else 0.0
        wf_sections.append(f"### {name}\n\n```\n{wf_df.to_string(index=False)}\n```\n")

        # CAPM vs SPY
        cm = capm(net, spy_open_ret.reindex(net.index))
        cm_pw = capm(net.loc[pw_mask], spy_open_ret.reindex(net.loc[pw_mask].index))

        # Ex-best-5 trades and ex-best-year
        ex5_sr = _ex_best_5_sharpe(daily, rep["pieces"], rep["contributions"])
        ex_yr_sr, best_yr = _ex_best_year_sharpe(net)

        # Paired bootstrap vs anchor (use post-warmup for V4_G)
        if name == "V4_G_regml_vt8":
            pboot = _paired_bootstrap_sr_diff(net.loc[pw_mask], anchor_net.loc[pw_mask], block=20, draws=2000)
        elif name == "V4_0_anchor_v3c8":
            pboot = {"diff": 0.0, "ci95_low": 0.0, "ci95_high": 0.0, "prob_gt_zero": 0.5}
        else:
            pboot = _paired_bootstrap_sr_diff(net, anchor_net, block=20, draws=2000)

        # DSR (both standalone N=8 and cumulative N=37)
        sr_series_for_dsr = net.loc[pw_mask] if name == "V4_G_regml_vt8" else net
        dsr_v4 = deflated_sharpe_ratio(sr_series_for_dsr, n_trials=len(specs))
        dsr_cum = deflated_sharpe_ratio(sr_series_for_dsr, n_trials=CUMULATIVE_TRIALS_PRIOR + len(specs))

        # Matched random-entry benchmark (200 draws)
        entry_counts = daily["new_entries"].to_numpy(dtype=int)
        avg_hold = int(round(trades["hold_bars"].mean())) if not trades.empty else 20
        start_idx = int(cal.searchsorted(pd.Timestamp(post_warmup_start))) if name == "V4_G_regml_vt8" else 0
        rb = _fast_matched_random_benchmark(
            entry_counts,
            avg_hold,
            eligible,
            opens,
            one_way_cost=cfg.one_way_cost_bps / 10_000.0,
            vol_target=vt,
            n_draws=200,
            seed=42,
            start_idx=start_idx,
        )
        obs_sr_cmp = _sharpe(sr_series_for_dsr)
        p_rand = float(np.mean(rb["_raw_srs"] >= obs_sr_cmp)) if rb["draws"] > 0 else 1.0

        # Trade expectancy (bps)
        exp_bps = float(trades["net_ret"].mean() * 10_000.0) if not trades.empty else 0.0
        win_rate = float((trades["net_ret"] > 0).mean() * 100.0) if not trades.empty else 0.0

        # Max concurrent & hard-cap verification
        max_gross = float(daily["gross_exposure"].max())
        assert max_gross <= cfg.max_gross_exposure + 1e-6, f"{name} violated gross cap: {max_gross}"
        max_conc = int(sim["daily"]["active_positions"].max())
        assert max_conc <= cfg.max_concurrent_positions, f"{name} violated concurrent cap: {max_conc}"

        row = {
            "strategy": name,
            "n_trades": int(len(trades)),
            "trades_per_week": round(ws["trades_per_week"], 3),
            "freq_pass_2_3": ws["frequency_pass"],
            "zero_week_pct": round(ws["zero_week_share"] * 100.0, 1),
            "band_2_3_pct": round(ws["band_share"] * 100.0, 1),
            "max_week": ws["max_week"],
            "max_zero_drought": ws["max_zero_drought"],
            "net_sharpe": round(_sharpe(net), 4),
            "pre_frozen_sr": round(_sharpe(net.loc[pre_mask]), 4),
            "frozen_25_26_sr": round(_sharpe(net.loc[froz_mask]), 4),
            "sec_matched_sr": round(_sharpe(net.loc[sec_mask]), 4),
            "post_warmup_sr": round(_sharpe(net.loc[pw_mask]), 4),
            "cagr_pct": round(_cagr(net) * 100.0, 2),
            "max_dd_pct": round(_max_dd(net) * 100.0, 2),
            "pw_max_dd_pct": round(_max_dd(net.loc[pw_mask]) * 100.0, 2),
            "win_rate_pct": round(win_rate, 2),
            "expectancy_bps": round(exp_bps, 2),
            "avg_gross_pct": round(float(daily["gross_exposure"].mean() * 100.0), 2),
            "annual_cost_pct": round(float(daily["cost_ret"].mean() * 252.0 * 100.0), 2),
            "spy_beta": round(float(cm["beta"]), 4),
            "alpha_ann_pct": round(float(cm["alpha_ann"] * 100.0), 2),
            "pw_alpha_ann_pct": round(float(cm_pw["alpha_ann"] * 100.0), 2),
            "sr_1_5x": round(_sharpe(rep_15["daily"]["net_ret"]), 4),
            "sr_2_0x": round(_sharpe(rep_20["daily"]["net_ret"]), 4),
            "sr_delay_1d": round(_sharpe(rep_d1["daily"]["net_ret"]), 4),
            "wf_pos_all_pct": round(wf_pos_all * 100.0, 1),
            "wf_pos_pre_pct": round(wf_pos_pre * 100.0, 1),
            "ex_best5_sr": round(ex5_sr, 4),
            "ex_best_year_sr": round(ex_yr_sr, 4),
            "best_year": best_yr,
            "boot_diff_vs_anchor": pboot["diff"],
            "boot_ci95_low": pboot["ci95_low"],
            "boot_ci95_high": pboot["ci95_high"],
            "rand_median_sr": rb["median_sr"],
            "rand_p95_sr": rb["p95_sr"],
            "p_random": round(p_rand, 4),
            "dsr_v4_n8": dsr_v4["dsr"],
            "dsr_cum_n37": dsr_cum["dsr"],
            "max_gross_pct": round(max_gross * 100.0, 2),
            "max_concurrent": max_conc,
        }
        rows.append(row)
        print(
            f"{name:28s} tr={row['n_trades']:4d} ({row['trades_per_week']:.2f}/wk) "
            f"SR={row['net_sharpe']:.3f} pwSR={row['post_warmup_sr']:.3f} "
            f"froz={row['frozen_25_26_sr']:.3f} DD={row['max_dd_pct']:.2f}% "
            f"alpha={row['alpha_ann_pct']:+.2f}% 1.5x={row['sr_1_5x']:.3f} "
            f"WF={row['wf_pos_all_pct']:.1f}% p_rand={row['p_random']:.3f}"
        )

    comp_df = pd.DataFrame(rows)
    comp_df.to_csv(REPORT_DIR / "STRATEGY_COMPARISON_V4.csv", index=False)
    comp_df.to_csv(REPORT_DIR / "TRIAL_REGISTRY_V4.csv", index=False)

    # 4. Sleeve attribution & correlation inside V4_C and V4_D
    attr_c, corr_c = _sleeve_attribution(bundles["V4_C_tri_sleeve_raw"]["replay"], cal, spy_open_ret)
    attr_d, corr_d = _sleeve_attribution(bundles["V4_D_tri_sleeve_vt8"]["replay"], cal, spy_open_ret)

    # 5. ML Ranking Audit
    ml_audit_path = OUT_DIR / "ml_audit_v4.csv"
    ml_audit.to_csv(ml_audit_path, index=False)
    ml_eval = ml_audit.dropna(subset=["realized_net_ret"]).copy()
    ml_fold_rows = []
    if not ml_eval.empty:
        ml_eval["y_win"] = (ml_eval["realized_net_ret"] > 0.0).astype(int)
        for fid, grp in ml_eval.groupby("fold_id"):
            auc = float(roc_auc_score(grp["y_win"], grp["p_win"])) if grp["y_win"].nunique() == 2 else np.nan
            brier = float(brier_score_loss(grp["y_win"], grp["p_win"]))
            ic = float(spearmanr(grp["expected_net_ret"], grp["realized_net_ret"]).statistic) if len(grp) > 5 else np.nan
            adm = grp[grp["admitted"]]
            ml_fold_rows.append(
                {
                    "fold_id": fid,
                    "n_candidates": int(len(grp)),
                    "n_admitted": int(len(adm)),
                    "admit_rate_pct": round(float(len(adm) / len(grp) * 100.0), 1),
                    "auc": round(auc, 4) if np.isfinite(auc) else np.nan,
                    "brier": round(brier, 4),
                    "ic_spearman": round(ic, 4) if np.isfinite(ic) else np.nan,
                    "all_avg_net_bps": round(float(grp["realized_net_ret"].mean() * 10_000.0), 1),
                    "adm_avg_net_bps": round(float(adm["realized_net_ret"].mean() * 10_000.0), 1) if not adm.empty else np.nan,
                }
            )
    ml_fold_df = pd.DataFrame(ml_fold_rows)
    if not ml_eval.empty:
        overall_auc = float(roc_auc_score(ml_eval["y_win"], ml_eval["p_win"])) if ml_eval["y_win"].nunique() == 2 else np.nan
        overall_brier = float(brier_score_loss(ml_eval["y_win"], ml_eval["p_win"]))
        overall_ic = float(spearmanr(ml_eval["expected_net_ret"], ml_eval["realized_net_ret"]).statistic)
        adm_all = ml_eval[ml_eval["admitted"]]
        rej_all = ml_eval[~ml_eval["admitted"]]
        overall_adm_bps = float(adm_all["realized_net_ret"].mean() * 10_000.0) if not adm_all.empty else 0.0
        overall_rej_bps = float(rej_all["realized_net_ret"].mean() * 10_000.0) if not rej_all.empty else 0.0
    else:
        overall_auc = overall_brier = overall_ic = overall_adm_bps = overall_rej_bps = np.nan

    # Latest end-2024 coefficients (used to score frozen 2025-2026)
    froz_coefs_md = ""
    if ml_diag["folds"]:
        last_fold = ml_diag["folds"][-1]
        coef_df = pd.DataFrame(
            {
                "feature": list(last_fold["clf_coef"].keys()),
                "logreg_p_win": list(last_fold["clf_coef"].values()),
                "ridge_mu_pos": list(last_fold["pos_coef"].values()),
                "ridge_mu_neg": list(last_fold["neg_coef"].values()),
            }
        ).sort_values("logreg_p_win", key=lambda s: s.abs(), ascending=False)
        froz_coefs_md = f"### Standardized Coefficients ({last_fold['fold_id']}, train_end={last_fold['train_end']}, n_train={last_fold['n_train']})\n\n```\n{coef_df.to_string(index=False)}\n```\n"

    # 6. Gate evaluation & best strategy summary
    def _gate_count(r: pd.Series) -> tuple[int, list[str]]:
        checks = {
            "freq_2_3": bool(r["freq_pass_2_3"]),
            "sr>=1.40": bool((r["post_warmup_sr"] if r["strategy"] == "V4_G_regml_vt8" else r["net_sharpe"]) >= 1.40),
            "dd>=-12%": bool((r["pw_max_dd_pct"] if r["strategy"] == "V4_G_regml_vt8" else r["max_dd_pct"]) >= -12.0),
            "exp>=60bp": bool(r["expectancy_bps"] >= 60.0),
            "sr_1.5x>0": bool(r["sr_1_5x"] > 0.0),
            "wf>=75%": bool(r["wf_pos_all_pct"] >= 75.0),
            "p_rand<0.05": bool(r["p_random"] < 0.05),
        }
        return sum(checks.values()), [k for k, v in checks.items() if v]

    best_row = comp_df.sort_values("net_sharpe", ascending=False).iloc[0]
    best_pw_row = comp_df.sort_values("post_warmup_sr", ascending=False).iloc[0]
    best_gates_n, best_gates_ok = _gate_count(best_row)
    all_clear = best_gates_n == 7
    verdict = "PROMOTE_TO_SHADOW" if all_clear else "RESEARCH_CANDIDATE_NOT_READY"

    spy_nav = (1.0 + spy_open_ret.reindex(cal).fillna(0.0)).cumprod()
    spy_sr = _sharpe(spy_open_ret.reindex(cal))
    spy_dd = _max_dd(spy_open_ret.reindex(cal)) * 100.0
    spy_cagr = _cagr(spy_open_ret.reindex(cal)) * 100.0

    _build_dashboard(curves, spy_nav, comp_df, corr_d, weekly_counts, OUT_DIR / "event_alpha_v4_dashboard.html")

    # 7. Write Markdown Reports
    hashes = {
        "ohlcv_sha256": hashlib.sha256(ohlcv_path.read_bytes()).hexdigest(),
        "form4_sha256": hashlib.sha256(f4_path.read_bytes()).hexdigest(),
        "post_warmup_start": post_warmup_start,
        "cumulative_trials": CUMULATIVE_TRIALS_PRIOR + len(specs),
        "runtime_sec": round(time.time() - t0, 2),
    }
    (OUT_DIR / "manifest_v4.json").write_text(json.dumps(hashes, indent=2))

    # DECISION_V4.md
    summary_cols = [
        "strategy", "n_trades", "trades_per_week", "freq_pass_2_3", "net_sharpe",
        "post_warmup_sr", "frozen_25_26_sr", "cagr_pct", "max_dd_pct", "expectancy_bps",
        "spy_beta", "alpha_ann_pct", "sr_1_5x", "wf_pos_all_pct", "p_random", "dsr_v4_n8", "dsr_cum_n37",
    ]
    decision_md = f"""# Event Alpha V4 — Decision Report

**Verdict:** `{verdict}`  
**Retrospective Disclosure:** All results below use the cached `2016-01-04` to `2026-12-15` OHLCV panel (`121` surviving equities, survivorship bias applies) and SEC Form 4 filings (`2016-01-06` to `2026-03-19`, signal dates through `2026-03-20`; no filings fabricated after `2026-03-20`). Zero parameters were tuned on `2025-2026`. Production V1, CCFA P4/P6, shadow DBs, AWS, and committed `reports/event_alpha_v3/` were untouched.

## Benchmark & Anchor Reconciliation
- **SPY buy-and-hold (`2016–2026`):** Sharpe `{spy_sr:.4f}`, CAGR `{spy_cagr:.2f}%`, Max DD `{spy_dd:.2f}%`
- **`V4_0_anchor_v3c8` (exact `4cf89ac` `V3-C vol target 8%`):** Sharpe `{comp_df.loc[0, 'net_sharpe']:.4f}` (expected `0.8713`), Max DD `{comp_df.loc[0, 'max_dd_pct']:.2f}%` (expected `-9.19%`) — reconciled.

## Top Result Summary
- **Highest Full-Period Net Sharpe:** `{best_row['strategy']}` — SR `{best_row['net_sharpe']:.4f}` (post-warmup `{best_row['post_warmup_sr']:.4f}`, frozen 2025–26 `{best_row['frozen_25_26_sr']:.4f}`), DD `{best_row['max_dd_pct']:.2f}%`, `{best_row['trades_per_week']:.3f}` trades/wk, beta `{best_row['spy_beta']:.3f}`, ann. alpha `{best_row['alpha_ann_pct']:+.2f}%`, `1.5x` SR `{best_row['sr_1_5x']:.4f}`, WF pos `{best_row['wf_pos_all_pct']:.1f}%`, `p_random={best_row['p_random']:.4f}`, DSR(N=8) `{best_row['dsr_v4_n8']:.4f}`, DSR(N=37) `{best_row['dsr_cum_n37']:.4f}`. Gates cleared: `{best_gates_n}/7` ({', '.join(best_gates_ok) if best_gates_ok else 'none'}).
- **Highest Post-Warmup (`{post_warmup_start}`–`2026-12-15`) Net Sharpe:** `{best_pw_row['strategy']}` — post-warmup SR `{best_pw_row['post_warmup_sr']:.4f}`, DD `{best_pw_row['pw_max_dd_pct']:.2f}%`.

## Full Strategy Comparison Table

```
{comp_df[summary_cols].to_string(index=False)}
```

## Acceptance Gates Checklist (Target: `2-3/wk`, `SR >= 1.40`, `DD >= -12%`, `exp >= 60bp`, `1.5x SR > 0`, `WF >= 75%`, `p_random < 0.05`)

"""
    for _, r in comp_df.iterrows():
        gn, gok = _gate_count(r)
        decision_md += f"- **`{r['strategy']}`**: `{gn}/7` gates ({', '.join(gok) if gok else 'none'})\n"

    decision_md += f"""
## Sleeve Attribution & Daily Return Correlation (`V4_D_tri_sleeve_vt8`)

```
{attr_d.to_string(index=False)}
```

Pairwise daily gross return correlation:
```
{corr_d.round(4).to_string()}
```

## Deliverables
- `reports/event_alpha_v4/STRATEGY_COMPARISON_V4.csv`
- `reports/event_alpha_v4/TRIAL_REGISTRY_V4.csv`
- `reports/event_alpha_v4/WALK_FORWARD_V4.md`
- `reports/event_alpha_v4/COST_AND_RISK_V4.md`
- `reports/event_alpha_v4/ML_RANKING_AUDIT_V4.md`
- `outputs/event_alpha_v4/event_alpha_v4_dashboard.html`
- `outputs/event_alpha_v4/ml_audit_v4.csv`
"""
    (REPORT_DIR / "DECISION_V4.md").write_text(decision_md)

    # WALK_FORWARD_V4.md
    wf_md = f"""# Event Alpha V4 — Walk-Forward Validation Report

Expanding half-year OOS blocks (`train >= 504` bars, `step = 126` bars, `embargo = 5` bars). Frozen `2025-2026` holdout blocks are labelled `FROZEN_2025_2026`.

## Summary Across Strategies
```
{comp_df[['strategy', 'net_sharpe', 'pre_frozen_sr', 'frozen_25_26_sr', 'sec_matched_sr', 'post_warmup_sr', 'wf_pos_pre_pct', 'wf_pos_all_pct']].to_string(index=False)}
```

## Per-Fold Breakdown

{''.join(wf_sections)}
"""
    (REPORT_DIR / "WALK_FORWARD_V4.md").write_text(wf_md)

    # COST_AND_RISK_V4.md
    cr_cols = [
        "strategy", "avg_gross_pct", "max_gross_pct", "max_concurrent", "annual_cost_pct",
        "net_sharpe", "sr_1_5x", "sr_2_0x", "sr_delay_1d", "ex_best5_sr",
        "ex_best_year_sr", "best_year", "boot_diff_vs_anchor", "boot_ci95_low", "boot_ci95_high",
        "rand_median_sr", "rand_p95_sr", "p_random", "spy_beta", "alpha_ann_pct",
    ]
    cr_md = f"""# Event Alpha V4 — Cost Stress, Risk Decomposition & Robustness Report

Strict baseline cost: `15 bps/side` (`30 bps` round-trip). All strategies enforce `gross <= 100%`, `single_pos <= 10%`, `sector <= 30%`, `concurrent <= 15` on every bar.

## Cost Stress, Execution Delay, Sensitivity & Random-Entry Control
```
{comp_df[cr_cols].to_string(index=False)}
```

## Unscaled Tri-Sleeve Attribution (`V4_C_tri_sleeve_raw`)
```
{attr_c.to_string(index=False)}
```

Pairwise daily gross return correlation (`V4_C`):
```
{corr_c.round(4).to_string()}
```

## Key Risk & Statistical Notes
- **Survivorship bias:** The `121`-equity universe consists of surviving liquid S&P names; hence the matched random-entry benchmark (`200` draws using identical daily entry count, hold length, universe, and vol targeting) is the critical null hypothesis check beyond `SR > 0`.
- **Multiple testing:** Cumulative DSR trial count is `37` (`16` Phase 1 + `2` V2 + `11` V3 overlays beyond anchor + `8` V4 strategies). Both `N=8` (V4 standalone) and `N=37` (cumulative) DSR values are reported.
- **Data boundary:** SEC Form 4 filings end on `signal_date = 2026-03-20` (SEC `2026q2`/`q3` ZIPs unavailable). Column `sec_matched_sr` isolates performance through `2026-03-20`.
"""
    (REPORT_DIR / "COST_AND_RISK_V4.md").write_text(cr_md)

    # ML_RANKING_AUDIT_V4.md
    ml_md = f"""# Event Alpha V4 — Expanding Purged OOS ML Ranking Audit

Model: `E[R_net] = P(win) * mu_pos - (1 - P(win)) * mu_neg - cost_rt`  
- Classifier: `SimpleImputer(median) -> StandardScaler -> LogisticRegression(C=0.1)`  
- Magnitude regressors: `SimpleImputer(median) -> StandardScaler -> Ridge(alpha=50.0)`  
- Purge rule: Every training trade strictly satisfies `exit_date <= train_end_date` (zero overlap even for 60d `S1` holds).  
- Frozen `2025-2026` holdout: Scored ONCE using the model trained strictly on resolved trades exiting on or before the last bar of `2024`.

## Overall Out-of-Sample Calibration
- Candidate events scored: `{len(ml_eval)}` (`admitted = {int(ml_eval['admitted'].sum()) if not ml_eval.empty else 0}`)
- ROC-AUC (`P(win)`): `{overall_auc:.4f}`
- Brier Score (`P(win)`): `{overall_brier:.4f}`
- Spearman IC (`E[R_net]` vs realized net return): `{overall_ic:.4f}`
- Admitted avg realized net return: `{overall_adm_bps:+.1f} bps` vs Rejected: `{overall_rej_bps:+.1f} bps`

## Per-Fold OOS Metrics
```
{ml_fold_df.to_string(index=False) if not ml_fold_df.empty else '(no folds)'}
```

{froz_coefs_md}
"""
    (REPORT_DIR / "ML_RANKING_AUDIT_V4.md").write_text(ml_md)

    print(f"Finished Event Alpha V4 in {time.time() - t0:.2f}s. Reports written to {REPORT_DIR}")


if __name__ == "__main__":
    main()
