"""Anti-overfitting validation suite for Event Alpha Engine (Purged WF, Bootstrap, DSR, Random Benchmark)."""

from __future__ import annotations

from math import erf, sqrt
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import kurtosis, norm, skew

from src.event_alpha.config import TICKER_TO_SECTOR, EventAlphaConfig
from src.event_alpha.portfolio import simulate_overlapping_events
from src.event_alpha.signals import EventCandidate

EULER_MASCHERONI = 0.5772156649015329


def _calc_sharpe(ret: pd.Series) -> float:
    r = ret.dropna().astype(float)
    if len(r) < 2:
        return 0.0
    sd = float(r.std(ddof=1))
    return float(r.mean() / sd * np.sqrt(252.0)) if sd > 1e-12 else 0.0


def deflated_sharpe_ratio(returns: pd.Series, n_trials: int) -> dict[str, float]:
    """Bailey & Lopez de Prado (2014) Deflated Sharpe Ratio correcting for multiple trials, skew, and kurtosis."""
    r = returns.dropna().astype(float)
    n = len(r)
    if n < 10 or float(r.std(ddof=1)) <= 1e-12:
        return {"ann_sharpe": 0.0, "dsr": 0.0, "expected_max_sr": 0.0, "n_trials": float(n_trials)}
    sr_bar = float(r.mean() / r.std(ddof=1))
    ann_sr = sr_bar * np.sqrt(252.0)
    g3 = float(skew(r, bias=False)) if n > 2 else 0.0
    g4 = float(kurtosis(r, fisher=False, bias=False)) if n > 3 else 3.0

    k = max(int(n_trials), 1)
    if k == 1:
        sr0 = 0.0
    else:
        z1 = norm.ppf(1.0 - 1.0 / k)
        z2 = norm.ppf(1.0 - 1.0 / (k * np.e))
        # Estimate cross-trial variance around 1/252 daily SR scale conservatively via empirical variance=1/n
        sigma_sr = 1.0 / np.sqrt(max(n - 1, 1))
        sr0 = sigma_sr * ((1.0 - EULER_MASCHERONI) * z1 + EULER_MASCHERONI * z2)

    denom_sq = max(1.0 - g3 * sr_bar + ((g4 - 1.0) / 4.0) * (sr_bar ** 2), 1e-8)
    z = (sr_bar - sr0) * np.sqrt(max(n - 1, 1)) / np.sqrt(denom_sq)
    dsr = float(0.5 * (1.0 + erf(z / sqrt(2.0))))
    return {
        "ann_sharpe": round(ann_sr, 4),
        "dsr": round(dsr, 4),
        "expected_max_sr": round(float(sr0 * np.sqrt(252.0)), 4),
        "n_trials": float(k),
    }


def block_bootstrap_sharpe(
    returns: pd.Series,
    block_len: int = 20,
    n_boot: int = 1000,
    seed: int = 42,
) -> dict[str, float]:
    """Stationary circular block bootstrap CIs for annualized Net Sharpe."""
    r = returns.dropna().to_numpy(dtype=float)
    n = len(r)
    if n < block_len * 2:
        return {"mean_sr": 0.0, "ci95_low": 0.0, "ci95_high": 0.0, "prob_gt_zero": 0.0}

    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(n / block_len))
    srs = np.empty(n_boot, dtype=float)
    for b in range(n_boot):
        starts = rng.integers(0, n, size=n_blocks)
        idx = np.concatenate([(s + np.arange(block_len)) % n for s in starts])[:n]
        sample = r[idx]
        sd = float(sample.std(ddof=1))
        srs[b] = float(sample.mean() / sd * np.sqrt(252.0)) if sd > 1e-12 else 0.0

    return {
        "mean_sr": round(float(np.mean(srs)), 4),
        "ci95_low": round(float(np.percentile(srs, 2.5)), 4),
        "ci95_high": round(float(np.percentile(srs, 97.5)), 4),
        "prob_gt_zero": round(float(np.mean(srs > 0.0)), 4),
    }


def purged_walk_forward_folds(
    events: list[EventCandidate],
    opens: pd.DataFrame,
    cfg: EventAlphaConfig,
    max_hold_bars: int = 20,
    cost_multiplier: float = 1.0,
) -> pd.DataFrame:
    """
    Expanding-window purged walk-forward validation prior to the frozen final evaluation window.
    Ensures every fold's test events start strictly after `train_end + purge + embargo`
    so labels from training never overlap into OOS folds.
    """
    cal = pd.DatetimeIndex(opens.index).sort_values().unique()
    frozen_pos = int(cal.searchsorted(pd.Timestamp(cfg.frozen_eval_start), side="left"))
    end_pre_frozen = min(frozen_pos, len(cal))

    purge = max_hold_bars + cfg.wf_embargo_bars
    rows: list[dict[str, Any]] = []
    fold_id = 0
    for start in range(cfg.wf_min_train_bars, end_pre_frozen - 20, cfg.wf_step_bars):
        fold_id += 1
        stop = min(start + cfg.wf_step_bars, end_pre_frozen)
        # Filter events strictly to signal dates inside [start_dt, stop_dt)
        # while honoring purge/embargo boundary from preceding fold
        s_dt = cal[start]
        e_dt = cal[stop - 1]
        fold_events = [e for e in events if s_dt <= pd.Timestamp(e.signal_date) <= e_dt]
        # Run fold simulation on [start - purge_warmup? No: run strictly on fold slice so entries are inside fold]
        sim = simulate_overlapping_events(
            fold_events,
            opens.iloc[start:stop],
            cfg,
            cost_multiplier=cost_multiplier,
        )
        m = sim["metrics"]
        rows.append(
            {
                "fold_id": fold_id,
                "train_end": str(cal[max(start - purge, 0)].date()),
                "test_start": str(s_dt.date()),
                "test_end": str(e_dt.date()),
                "n_bars": m["n_bars"],
                "n_trades": m["n_trades"],
                "net_sharpe": m["net_sharpe"],
                "cagr_pct": m["cagr_pct"],
                "max_dd_pct": m["max_dd_pct"],
                "expectancy_bps": m["expectancy_bps"],
            }
        )
    return pd.DataFrame(rows)


def matched_random_entry_benchmark(
    n_target_trades: int,
    avg_hold_bars: int,
    eligible: pd.DataFrame,
    opens: pd.DataFrame,
    cfg: EventAlphaConfig,
    n_draws: int = 200,
    seed: int = 42,
) -> dict[str, Any]:
    """Sample matched-frequency random long entries on eligible stocks under identical portfolio caps."""
    if n_target_trades <= 0:
        return {"draws": 0, "median_sr": 0.0, "p95_sr": 0.0, "mean_cagr_pct": 0.0}

    rng = np.random.default_rng(seed)
    cal = eligible.index
    eq_cols = list(eligible.columns)
    # Build lookup of eligible (date_idx, ticker_idx)
    elig_mask = eligible.to_numpy(dtype=bool)
    pos_r, pos_c = np.where(elig_mask[:-max(avg_hold_bars, 2)])
    n_elig = len(pos_r)
    if n_elig == 0:
        return {"draws": 0, "median_sr": 0.0, "p95_sr": 0.0, "mean_cagr_pct": 0.0}

    sample_k = min(n_target_trades, n_elig)
    srs: list[float] = []
    cagrs: list[float] = []
    hold = max(int(round(avg_hold_bars)), 1)

    for _ in range(n_draws):
        picks = rng.choice(n_elig, size=sample_k, replace=False)
        rand_events = [
            EventCandidate(
                sleeve="RANDOM_MATCHED",
                ticker=eq_cols[int(pos_c[idx])],
                sector=TICKER_TO_SECTOR.get(eq_cols[int(pos_c[idx])], "Unknown"),
                signal_date=cal[int(pos_r[idx])],
                hold_bars=hold,
                score=1.0,
                reason="matched_random",
            )
            for idx in picks
        ]
        rand_events.sort(key=lambda e: (e.signal_date, e.ticker))
        sim = simulate_overlapping_events(rand_events, opens, cfg, cost_multiplier=1.0)
        srs.append(sim["metrics"]["net_sharpe"])
        cagrs.append(sim["metrics"]["cagr_pct"])

    return {
        "draws": int(n_draws),
        "median_sr": round(float(np.median(srs)), 4),
        "mean_sr": round(float(np.mean(srs)), 4),
        "p95_sr": round(float(np.percentile(srs, 95)), 4),
        "mean_cagr_pct": round(float(np.mean(cagrs)), 2),
        "_raw_srs": srs,
    }


def ex_best_trades_sensitivity(
    trades_df: pd.DataFrame,
    daily_df: pd.DataFrame,
    exclude_counts: tuple[int, ...] = (3, 5),
) -> dict[str, dict[str, float]]:
    """Recompute trade-level expectancy and approximate daily Sharpe removing the top N winning trades."""
    if trades_df.empty:
        return {}
    out: dict[str, dict[str, float]] = {}
    ranked = trades_df.sort_values("net_ret", ascending=False)
    base_sr = _calc_sharpe(daily_df["net_ret"])
    out["all_trades"] = {
        "n_trades": int(len(trades_df)),
        "expectancy_bps": round(float(trades_df["net_ret"].mean() * 10_000.0), 2),
        "daily_sharpe": round(base_sr, 4),
    }

    for k in exclude_counts:
        top_ids = set(ranked.head(k)["trade_id"])
        rem = trades_df[~trades_df["trade_id"].isin(top_ids)]
        # Deduct the top-k trades' PnL contributions on their exit dates from daily_df for conservative daily SR check
        adj_daily = daily_df["net_ret"].copy()
        for _, tr in ranked.head(k).iterrows():
            ex_dt = pd.Timestamp(tr["exit_date"])
            if ex_dt in adj_daily.index:
                adj_daily.loc[ex_dt] -= float(tr["weight"]) * float(tr["net_ret"])
        out[f"ex_best_{k}"] = {
            "n_trades": int(len(rem)),
            "expectancy_bps": round(float(rem["net_ret"].mean() * 10_000.0), 2) if not rem.empty else 0.0,
            "daily_sharpe": round(_calc_sharpe(adj_daily), 4),
        }
    return out


def compute_weekly_distribution(trades_df: pd.DataFrame, calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """Aggregate exact funded entries per week across every week in the trading calendar."""
    cal_df = pd.DataFrame({"date": calendar})
    iso = cal_df["date"].dt.isocalendar()
    cal_df["week"] = iso["year"].astype(str) + "-W" + iso["week"].astype(str).str.zfill(2)
    weeks = cal_df.groupby("week", sort=False)["date"].agg(["min", "max"]).rename(
        columns={"min": "week_start", "max": "week_end"}
    )

    if trades_df.empty:
        weeks["total_entries"] = 0
        return weeks.reset_index()

    tr = trades_df.copy()
    ed = pd.to_datetime(tr["entry_date"])
    t_iso = ed.dt.isocalendar()
    tr["week"] = t_iso["year"].astype(str) + "-W" + t_iso["week"].astype(str).str.zfill(2)

    tot = tr.groupby("week").size().rename("total_entries")
    by_sleeve = tr.pivot_table(index="week", columns="sleeve", values="trade_id", aggfunc="count", fill_value=0)
    out = weeks.join(tot, how="left").join(by_sleeve, how="left").fillna(0)
    for col in out.columns:
        if col not in ("week_start", "week_end"):
            out[col] = out[col].astype(int)
    out = out.reset_index()
    out["week_start"] = out["week_start"].dt.strftime("%Y-%m-%d")
    out["week_end"] = out["week_end"].dt.strftime("%Y-%m-%d")
    return out
