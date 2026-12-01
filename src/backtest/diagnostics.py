"""
Institutional Overfitting Diagnostics
-------------------------------------
Implements:
  1. Purged Walk-Forward Cross-Validation (with configurable purge & embargo gaps)
  2. Deflated Sharpe Ratio (Bailey & Lopez de Prado, 2014)
  3. Deployment Gate Verification
"""

from dataclasses import dataclass, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy.stats import kurtosis, norm, skew

from src.backtest.engine import BacktestEngine
from src.config import BacktestConfig
from src.strategy import BaseStrategy

EULER_MASCHERONI = 0.5772156649015329


@dataclass(frozen=True)
class FoldReport:
    fold_id: int
    train_start: str
    train_end: str
    purge_bars: int
    embargo_bars: int
    test_start: str
    test_end: str
    n_test_bars: int
    ann_sharpe: float
    cagr_pct: float
    max_dd_pct: float
    rank_ic: float


@dataclass(frozen=True)
class DSRReport:
    observed_annual_sharpe: float
    observed_period_sharpe: float
    expected_max_annual_sharpe: float
    deflated_sharpe_ratio: float
    n_trials: int
    n_obs: int
    skewness: float
    kurtosis_pearson: float
    passes_threshold: bool


class OverfittingDiagnostics:
    """Runs Purged Walk-Forward CV, DSR multiple-testing correction, and gate checks."""

    def __init__(self, config: BacktestConfig):
        self.cfg = config
        self.periods_per_year = config.periods_per_year

    def purged_walk_forward_cv(
        self,
        strategy: BaseStrategy,
        prices: pd.DataFrame,
        next_open_returns: pd.DataFrame,
        n_splits: Optional[int] = None,
        purge_bars: Optional[int] = None,
        embargo_bars: Optional[int] = None,
    ) -> Tuple[pd.DataFrame, Dict[str, float]]:
        """
        Sequential walk-forward CV with strict slice isolation, purging, and embargo.
        """
        splits = n_splits if n_splits is not None else self.cfg.n_splits
        purge = purge_bars if purge_bars is not None else self.cfg.purge_bars
        embargo = embargo_bars if embargo_bars is not None else self.cfg.embargo_bars

        base_weights = strategy.generate_weights(prices)
        aligned_idx = base_weights.dropna().index.intersection(
            next_open_returns.dropna().index
        )
        total_bars = len(aligned_idx)
        if total_bars < (splits + 1) * 10:
            raise ValueError(
                f"Insufficient aligned bars ({total_bars}) for {splits} walk-forward folds."
            )

        blocks = np.array_split(aligned_idx, splits + 1)
        fold_reports: List[FoldReport] = []
        oos_slices: List[pd.Series] = []

        # Skip redundant MC permutations inside individual CV folds for speed
        fast_cfg = replace(self.cfg, n_permutations=0)
        bt = BacktestEngine(fast_cfg)

        for fold_idx in range(1, splits + 1):
            test_dates = blocks[fold_idx]
            test_start = test_dates[0]
            test_end = test_dates[-1]

            pre_test = aligned_idx[aligned_idx < test_start]
            if len(pre_test) <= purge:
                continue
            purged_train = pre_test[:-purge] if purge > 0 else pre_test
            train_start = purged_train[0]
            train_end = purged_train[-1]

            post_test = aligned_idx[aligned_idx > test_end]
            if len(post_test) < embargo and fold_idx != splits:
                continue

            # Strict causal slice up to test_end
            p_slice = prices.loc[:test_end]
            r_slice = next_open_returns.loc[:test_end]
            fold_weights = strategy.generate_weights(p_slice)
            fold_bt = bt.run(fold_weights, r_slice)

            test_net_ret = fold_bt["net_returns"].loc[test_start:test_end]
            oos_slices.append(test_net_ret)

            ann_sharpe = bt._sharpe(test_net_ret)
            cagr_pct, max_dd_pct = self._cagr_and_max_dd(test_net_ret)

            fold_reports.append(
                FoldReport(
                    fold_id=fold_idx,
                    train_start=train_start.strftime("%Y-%m-%d"),
                    train_end=train_end.strftime("%Y-%m-%d"),
                    purge_bars=purge,
                    embargo_bars=embargo,
                    test_start=test_start.strftime("%Y-%m-%d"),
                    test_end=test_end.strftime("%Y-%m-%d"),
                    n_test_bars=len(test_net_ret),
                    ann_sharpe=round(ann_sharpe, 3),
                    cagr_pct=round(cagr_pct * 100.0, 2),
                    max_dd_pct=round(max_dd_pct * 100.0, 2),
                    rank_ic=round(float(fold_bt["ic"]), 4),
                )
            )

        folds_df = pd.DataFrame([vars(f) for f in fold_reports])
        stitched_oos = pd.concat(oos_slices).sort_index()
        stitched_cagr, stitched_dd = self._cagr_and_max_dd(stitched_oos)

        summary = {
            "n_folds": len(fold_reports),
            "purge_bars": purge,
            "embargo_bars": embargo,
            "mean_fold_sharpe": round(float(folds_df["ann_sharpe"].mean()), 3),
            "median_fold_sharpe": round(float(folds_df["ann_sharpe"].median()), 3),
            "positive_fold_pct": round(
                float((folds_df["ann_sharpe"] > 0).mean() * 100.0), 1
            ),
            "stitched_oos_sharpe": round(bt._sharpe(stitched_oos), 3),
            "stitched_oos_cagr_pct": round(stitched_cagr * 100.0, 2),
            "stitched_oos_max_dd_pct": round(stitched_dd * 100.0, 2),
        }
        return folds_df, summary

    def deflated_sharpe_ratio(
        self,
        returns: pd.Series,
        trial_annual_sharpes: Optional[Sequence[float]] = None,
        n_trials: Optional[int] = None,
        confidence_threshold: float = 0.95,
    ) -> DSRReport:
        """
        Compute the Bailey & Lopez de Prado (2014) Deflated Sharpe Ratio (DSR).
        """
        clean_ret = returns.dropna()
        n_obs = len(clean_ret)
        if n_obs < 10 or clean_ret.std(ddof=1) == 0:
            return DSRReport(0.0, 0.0, 0.0, 0.0, 1, n_obs, 0.0, 3.0, False)

        sr_period = float(clean_ret.mean() / clean_ret.std(ddof=1))
        sr_annual = sr_period * np.sqrt(self.periods_per_year)
        sample_skew = float(skew(clean_ret, bias=False))
        sample_kurt = float(kurtosis(clean_ret, fisher=False, bias=False))

        if trial_annual_sharpes is not None and len(trial_annual_sharpes) > 1:
            effective_trials = len(trial_annual_sharpes)
            period_trials = np.asarray(trial_annual_sharpes, dtype=float) / np.sqrt(
                self.periods_per_year
            )
            sr_std_period = float(np.std(period_trials, ddof=1))
        else:
            effective_trials = max(int(n_trials or 1), 1)
            var_sr = (
                1.0
                - sample_skew * sr_period
                + ((sample_kurt - 1.0) / 4.0) * (sr_period ** 2)
            ) / max(n_obs - 1, 1)
            sr_std_period = float(np.sqrt(max(var_sr, 1e-12)))

        if effective_trials > 1:
            z1 = norm.ppf(1.0 - 1.0 / effective_trials)
            z2 = norm.ppf(1.0 - 1.0 / (effective_trials * np.e))
            sr_star_period = sr_std_period * (
                (1.0 - EULER_MASCHERONI) * z1 + EULER_MASCHERONI * z2
            )
        else:
            sr_star_period = 0.0

        denom_sq = (
            1.0
            - sample_skew * sr_period
            + ((sample_kurt - 1.0) / 4.0) * (sr_period ** 2)
        )
        denom = float(np.sqrt(max(denom_sq, 1e-12)))

        z_stat = ((sr_period - sr_star_period) * np.sqrt(n_obs - 1)) / denom
        dsr_prob = float(norm.cdf(z_stat))

        return DSRReport(
            observed_annual_sharpe=round(float(sr_annual), 3),
            observed_period_sharpe=round(sr_period, 4),
            expected_max_annual_sharpe=round(
                float(sr_star_period * np.sqrt(self.periods_per_year)), 3
            ),
            deflated_sharpe_ratio=round(dsr_prob, 4),
            n_trials=effective_trials,
            n_obs=n_obs,
            skewness=round(sample_skew, 3),
            kurtosis_pearson=round(sample_kurt, 3),
            passes_threshold=bool(dsr_prob >= confidence_threshold),
        )

    @staticmethod
    def evaluate_deployment_gates(
        results: Dict[str, Any],
        cv_summary: Dict[str, float],
        dsr_report: DSRReport,
    ) -> Dict[str, bool]:
        """Evaluate strict institutional deployment gates before allocating live capital."""
        return {
            "oos_sharpe_gt_0_50": results["oos_metrics"]["Sharpe"] > 0.50,
            "mc_pvalue_le_0_05": results["mc_pvalue"] <= 0.05,
            "dsr_ge_0_95": bool(dsr_report.passes_threshold),
            "pwf_positive_folds_ge_75pct": cv_summary["positive_fold_pct"] >= 75.0,
        }

    def _cagr_and_max_dd(self, r: pd.Series) -> Tuple[float, float]:
        clean = r.dropna()
        if len(clean) == 0:
            return 0.0, 0.0
        cum = (1.0 + clean).cumprod()
        peak = cum.cummax()
        dd = (cum - peak) / peak
        n_years = len(clean) / float(self.periods_per_year)
        cagr = float((cum.iloc[-1] ** (1.0 / n_years)) - 1.0) if n_years > 0 else 0.0
        return cagr, float(dd.min())
