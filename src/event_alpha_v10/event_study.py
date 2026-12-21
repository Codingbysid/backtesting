"""Independent event studies, quintile monotonicity, rank IC, and clustered uncertainty."""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from src.event_alpha.config import SECTOR_TO_ETF
from src.event_alpha_v10.config import V10Config


def _forward_open_return(opens: pd.DataFrame, ticker: str, entry_idx: int, horizon: int) -> float:
    if ticker not in opens.columns:
        return np.nan
    ex_idx = entry_idx + horizon
    if entry_idx < 0 or ex_idx >= len(opens):
        return np.nan
    o0 = float(opens.iat[entry_idx, opens.columns.get_loc(ticker)])
    o1 = float(opens.iat[ex_idx, opens.columns.get_loc(ticker)])
    if not (np.isfinite(o0) and o0 > 0.0 and np.isfinite(o1) and o1 > 0.0):
        return np.nan
    return o1 / o0 - 1.0


def _issuer_clustered_se(values: np.ndarray, issuers: np.ndarray) -> float:
    """Cluster-robust standard error of the mean grouped by issuer."""
    n = len(values)
    if n < 2:
        return np.nan
    mu = float(np.mean(values))
    uniq = np.unique(issuers)
    g = len(uniq)
    if g < 2:
        return float(np.std(values, ddof=1) / np.sqrt(n))
    ss = 0.0
    for u in uniq:
        mask = issuers == u
        ss += float(np.sum(values[mask] - mu)) ** 2
    dof = (g / (g - 1.0)) * ((n - 1.0) / max(n - 1.0, 1.0))
    var = dof * ss / (n ** 2)
    return float(np.sqrt(max(var, 0.0)))


def attach_forward_returns(
    study_df: pd.DataFrame,
    opens: pd.DataFrame,
    horizons: tuple[int, ...] = (5, 10, 20, 40, 60),
    cost_rt: float = 0.0030,
) -> pd.DataFrame:
    """Attach forward Next-Open gross/net, SPY-relative, and sector-ETF-relative returns."""
    if study_df.empty:
        return study_df.copy()
    cal = pd.DatetimeIndex(opens.index)
    date_to_pos = {d: i for i, d in enumerate(cal)}
    df = study_df.copy()
    spy_col = "SPY"

    for h in horizons:
        gross = []
        spy_ex = []
        sec_ex = []
        neg_spy = []
        for row in df.itertuples(index=False):
            ex_dt = pd.Timestamp(row.execution_date).normalize()
            e_i = date_to_pos.get(ex_dt)
            if e_i is None:
                gross.append(np.nan)
                spy_ex.append(np.nan)
                sec_ex.append(np.nan)
                neg_spy.append(False)
                continue
            gr = _forward_open_return(opens, str(row.ticker), e_i, h)
            sr = _forward_open_return(opens, spy_col, e_i, h)
            etf = SECTOR_TO_ETF.get(str(row.sector), "")
            er = _forward_open_return(opens, etf, e_i, h) if etf else np.nan
            gross.append(gr)
            spy_ex.append(gr - sr if (np.isfinite(gr) and np.isfinite(sr)) else np.nan)
            sec_ex.append(gr - er if (np.isfinite(gr) and np.isfinite(er)) else np.nan)
            neg_spy.append(bool(np.isfinite(sr) and sr < 0.0))
        df[f"fwd_gross_{h}"] = gross
        df[f"fwd_net_{h}"] = np.asarray(gross, dtype=float) - cost_rt
        df[f"fwd_vs_spy_{h}"] = spy_ex
        df[f"fwd_vs_sec_{h}"] = sec_ex
        df[f"neg_spy_{h}"] = neg_spy
    return df


def summarize_event_study(
    study_with_fwd: pd.DataFrame,
    sleeve_name: str,
    primary_horizon: int,
    horizons: tuple[int, ...] = (5, 10, 20, 40, 60),
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return (event_study_df, quintile_df, ic_df) for one fundamental signal."""
    if study_with_fwd.empty:
        empty_ev = pd.DataFrame([{"sleeve": sleeve_name, "status": "INSUFFICIENT_COVERAGE", "horizon": primary_horizon, "n_obs": 0}])
        return empty_ev, pd.DataFrame(), pd.DataFrame()

    ev_rows = []
    q_rows = []
    ic_rows = []
    df = study_with_fwd.copy()
    df["year"] = pd.to_datetime(df["signal_date"]).dt.year

    for h in horizons:
        g_col = f"fwd_gross_{h}"
        n_col = f"fwd_net_{h}"
        s_col = f"fwd_vs_spy_{h}"
        i_col = f"fwd_vs_sec_{h}"
        neg_col = f"neg_spy_{h}"

        # Top-20% event subset
        top = df.loc[df["is_top20"] & df[g_col].notna()].copy()
        if not top.empty:
            arr_g = top[g_col].to_numpy(dtype=float)
            arr_n = top[n_col].to_numpy(dtype=float)
            arr_s = top[s_col].dropna().to_numpy(dtype=float)
            arr_i = top[i_col].dropna().to_numpy(dtype=float)
            se_clu = _issuer_clustered_se(arr_n, top["ticker"].to_numpy())
            se_spy = _issuer_clustered_se(top[s_col].dropna().to_numpy(dtype=float), top.loc[top[s_col].notna(), "ticker"].to_numpy())
            neg_sub = top.loc[top[neg_col], n_col].dropna()
            yr_means = top.groupby("year")[n_col].mean()
            ev_rows.append(
                {
                    "sleeve": sleeve_name,
                    "status": "OK",
                    "horizon": h,
                    "is_primary": h == primary_horizon,
                    "subset": "top20",
                    "n_obs": int(len(top)),
                    "unique_issuers": int(top["ticker"].nunique()),
                    "gross_mean_bps": float(np.mean(arr_g) * 1e4),
                    "net_mean_bps": float(np.mean(arr_n) * 1e4),
                    "net_median_bps": float(np.median(arr_n) * 1e4),
                    "net_clustered_se_bps": float(se_clu * 1e4) if np.isfinite(se_clu) else np.nan,
                    "net_t_clustered": float(np.mean(arr_n) / se_clu) if (np.isfinite(se_clu) and se_clu > 1e-12) else np.nan,
                    "win_rate_pct": float(np.mean(arr_n > 0.0) * 100.0),
                    "vs_spy_bps": float(np.mean(arr_s) * 1e4) if len(arr_s) else np.nan,
                    "vs_spy_t_clustered": float(np.mean(arr_s) / se_spy) if (len(arr_s) and np.isfinite(se_spy) and se_spy > 1e-12) else np.nan,
                    "vs_sector_bps": float(np.mean(arr_i) * 1e4) if len(arr_i) else np.nan,
                    "p05_bps": float(np.percentile(arr_n, 5) * 1e4),
                    "p95_bps": float(np.percentile(arr_n, 95) * 1e4),
                    "neg_spy_net_bps": float(neg_sub.mean() * 1e4) if not neg_sub.empty else np.nan,
                    "positive_years": int((yr_means > 0).sum()),
                    "total_years": int(len(yr_means)),
                }
            )

        # Quintile analysis on ALL valid contemporaneous observations
        all_h = df.loc[df[g_col].notna() & df["industry_pct"].notna()].copy()
        if len(all_h) >= 25:
            # Strict historical quintiles using industry_pct already computed point-in-time (zero future cutoff)
            all_h["quintile"] = pd.cut(
                all_h["industry_pct"],
                bins=[-0.001, 0.20, 0.40, 0.60, 0.80, 1.001],
                labels=[1, 2, 3, 4, 5],
            ).astype(int)
            q_means = {}
            q_sec_means = {}
            for q in (1, 2, 3, 4, 5):
                sub = all_h.loc[all_h["quintile"] == q]
                if sub.empty:
                    continue
                m_net = float(sub[n_col].mean() * 1e4)
                m_sec = float(sub[i_col].mean() * 1e4) if sub[i_col].notna().any() else np.nan
                q_means[q] = m_net
                q_sec_means[q] = m_sec
                q_rows.append(
                    {
                        "sleeve": sleeve_name,
                        "horizon": h,
                        "is_primary": h == primary_horizon,
                        "quintile": f"Q{q}",
                        "n_obs": int(len(sub)),
                        "gross_mean_bps": float(sub[g_col].mean() * 1e4),
                        "net_mean_bps": m_net,
                        "vs_spy_bps": float(sub[s_col].mean() * 1e4) if sub[s_col].notna().any() else np.nan,
                        "vs_sector_bps": m_sec,
                        "win_rate_pct": float((sub[n_col] > 0).mean() * 100.0),
                    }
                )
            if 1 in q_means and 5 in q_means:
                mono = bool(all(q_means.get(k, -1e9) <= q_means.get(k + 1, 1e9) for k in (1, 2, 3, 4)))
                q_rows.append(
                    {
                        "sleeve": sleeve_name,
                        "horizon": h,
                        "is_primary": h == primary_horizon,
                        "quintile": "Q5_minus_Q1",
                        "n_obs": int(len(all_h)),
                        "gross_mean_bps": float(q_means[5] - q_means[1]),
                        "net_mean_bps": float(q_means[5] - q_means[1]),
                        "vs_spy_bps": float(q_means[5] - q_means[1]),
                        "vs_sector_bps": float(q_sec_means[5] - q_sec_means[1]) if (np.isfinite(q_sec_means.get(5, np.nan)) and np.isfinite(q_sec_means.get(1, np.nan))) else np.nan,
                        "win_rate_pct": np.nan,
                        "monotonic": mono,
                    }
                )

            # Rank IC (Spearman) overall & mean annual IC
            ic_stat = spearmanr(all_h["industry_pct"], all_h[n_col]).statistic
            ic_sec = spearmanr(all_h["industry_pct"], all_h[i_col].fillna(0.0)).statistic if all_h[i_col].notna().all() else (
                spearmanr(all_h.loc[all_h[i_col].notna(), "industry_pct"], all_h.loc[all_h[i_col].notna(), i_col]).statistic
                if all_h[i_col].notna().sum() >= 10 else np.nan
            )
            yr_ics = []
            for yr, ygrp in all_h.groupby("year"):
                if len(ygrp) >= 10:
                    val = spearmanr(ygrp["industry_pct"], ygrp[n_col]).statistic
                    if np.isfinite(val):
                        yr_ics.append((yr, float(val)))
            ic_rows.append(
                {
                    "sleeve": sleeve_name,
                    "horizon": h,
                    "is_primary": h == primary_horizon,
                    "n_obs": int(len(all_h)),
                    "rank_ic_net": float(ic_stat) if np.isfinite(ic_stat) else np.nan,
                    "rank_ic_sector_adj": float(ic_sec) if np.isfinite(ic_sec) else np.nan,
                    "mean_annual_ic": float(np.mean([v for _, v in yr_ics])) if yr_ics else np.nan,
                    "positive_ic_years": int(sum(1 for _, v in yr_ics if v > 0)),
                    "total_ic_years": int(len(yr_ics)),
                }
            )

    return pd.DataFrame(ev_rows), pd.DataFrame(q_rows), pd.DataFrame(ic_rows)
