"""Vectorized zero-lookahead backtest engine supporting continuous multi-asset weights."""

from typing import Dict, Optional, Union

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from src.config import BacktestConfig


class BacktestEngine:
    """Evaluates continuous or discrete portfolio weights against next-bar Open returns."""

    def __init__(self, config: BacktestConfig):
        self.cfg = config

    def _normalize_weights(
        self,
        weights: Union[pd.DataFrame, pd.Series],
        returns: pd.DataFrame,
    ) -> pd.DataFrame:
        if isinstance(weights, pd.Series):
            col = weights.name if weights.name in returns.columns else returns.columns[0]
            w_df = weights.to_frame(name=col)
        else:
            w_df = weights.copy()

        common_cols = [c for c in w_df.columns if c in returns.columns]
        if not common_cols:
            raise ValueError("No overlapping asset columns between weights and returns.")
        return w_df[common_cols].astype(float)

    def run(
        self,
        weights: Union[pd.DataFrame, pd.Series],
        next_open_returns: pd.DataFrame,
        benchmark_ticker: Optional[str] = None,
        extra_delay_bars: int = 0,
    ) -> Dict:
        """
        Run vectorized backtest with transaction costs, IS/OOS split, and MC test.

        `weights` at bar `t` execute against `next_open_returns` at bar `t`
        (which already represent bar `t+1` Open -> bar `t+2` Open). Setting
        `extra_delay_bars=1` adds a full extra bar lag as a leakage stress test.
        """
        w_df = self._normalize_weights(weights, next_open_returns)
        if extra_delay_bars > 0:
            w_df = w_df.shift(extra_delay_bars)

        common_idx = w_df.dropna().index.intersection(next_open_returns.dropna().index)
        if len(common_idx) < 2:
            raise ValueError("Insufficient overlapping observations for backtest.")

        exec_w = w_df.loc[common_idx].clip(lower=-1.0, upper=1.0)
        asset_rets = next_open_returns.loc[common_idx, exec_w.columns]

        gross_ret = (exec_w * asset_rets).sum(axis=1)
        turnover = exec_w.diff().abs().sum(axis=1)
        turnover.iloc[0] = exec_w.iloc[0].abs().sum()
        tx_cost = turnover * (self.cfg.tx_cost_bps / 10000.0)
        net_ret = (gross_ret - tx_cost).rename("net_returns")

        bench_col = benchmark_ticker or self.cfg.benchmark_ticker
        if bench_col in next_open_returns.columns:
            bench_ret = next_open_returns.loc[common_idx, bench_col].rename(bench_col)
        else:
            bench_ret = asset_rets.mean(axis=1).rename("EqualWeightUniverse")

        split_idx = min(max(int(len(net_ret) * self.cfg.oos_split_ratio), 1), len(net_ret) - 1)
        is_ret = net_ret.iloc[:split_idx]
        oos_ret = net_ret.iloc[split_idx:]
        oos_start = common_idx[split_idx].strftime("%Y-%m-%d")

        # Cross-sectional/time-series Rank IC between weights and next-open returns
        flat_w = exec_w.values.ravel()
        flat_r = asset_rets.values.ravel()
        if np.std(flat_w) > 0 and np.std(flat_r) > 0:
            ic, ic_pval = spearmanr(flat_w, flat_r)
        else:
            ic, ic_pval = 0.0, 1.0

        # Monte Carlo permutation test shuffling row timestamps of target weights
        actual_sharpe = self._sharpe(net_ret)
        perm_sharpes = np.zeros(self.cfg.n_permutations, dtype=float)
        if self.cfg.n_permutations > 0:
            rng = np.random.default_rng(self.cfg.random_seed)
            w_vals = exec_w.values
            r_vals = asset_rets.values
            scale = np.sqrt(self.cfg.periods_per_year)
            for i in range(self.cfg.n_permutations):
                perm_idx = rng.permutation(len(w_vals))
                p_ret = (w_vals[perm_idx] * r_vals).sum(axis=1)
                sd = p_ret.std(ddof=1)
                perm_sharpes[i] = (p_ret.mean() / sd) * scale if sd > 0 else 0.0
            mc_pvalue = float(np.mean(perm_sharpes >= actual_sharpe))
        else:
            mc_pvalue = float("nan")

        return {
            "dates": common_idx,
            "oos_start": oos_start,
            "weights": exec_w,
            "gross_returns": gross_ret,
            "turnover": turnover,
            "net_returns": net_ret,
            "benchmark_returns": bench_ret,
            "full_metrics": self._compute_metrics(net_ret),
            "is_metrics": self._compute_metrics(is_ret),
            "oos_metrics": self._compute_metrics(oos_ret),
            "bench_metrics": self._compute_metrics(bench_ret),
            "ic": float(ic) if np.isfinite(ic) else 0.0,
            "ic_pval": float(ic_pval) if np.isfinite(ic_pval) else 1.0,
            "mc_pvalue": mc_pvalue,
            "perm_sharpes": perm_sharpes,
        }

    def _sharpe(self, r: pd.Series) -> float:
        clean = r.dropna()
        if len(clean) < 2:
            return 0.0
        sd = float(clean.std(ddof=1))
        if sd == 0.0:
            return 0.0
        return float((clean.mean() / sd) * np.sqrt(self.cfg.periods_per_year))

    def _compute_metrics(self, r: pd.Series) -> Dict[str, float]:
        clean = r.dropna()
        if len(clean) < 2:
            return {
                "CAGR": 0.0,
                "Ann_Vol": 0.0,
                "Sharpe": 0.0,
                "Max_DD": 0.0,
                "Win_Rate": 0.0,
            }
        cum = (1.0 + clean).cumprod()
        peak = cum.cummax()
        dd = (cum - peak) / peak
        n_years = len(clean) / float(self.cfg.periods_per_year)
        cagr = float((cum.iloc[-1] ** (1.0 / n_years)) - 1.0) if n_years > 0 else 0.0
        ann_vol = float(clean.std(ddof=1) * np.sqrt(self.cfg.periods_per_year))
        return {
            "CAGR": round(cagr * 100.0, 2),
            "Ann_Vol": round(ann_vol * 100.0, 2),
            "Sharpe": round(self._sharpe(clean), 2),
            "Max_DD": round(float(dd.min()) * 100.0, 2),
            "Win_Rate": round(float((clean > 0).mean() * 100.0), 2),
        }
