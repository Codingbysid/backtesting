"""
Cross-Layer Chokepoint Friction Alpha (CCFA) Strategy
-----------------------------------------------------
Subclasses BaseStrategy for strict bar t -> t+1 Open execution.
All exogenous signals are reindexed to prices.index and standardized using
strictly backward-looking rolling windows inside generate_weights().
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.strategy import BaseStrategy


class CCFAStrategy(BaseStrategy):
    name = "CCFA_Chokepoint_Friction_Fade"

    VALID_FUSION_MODES = ("separate_z", "ais_only", "buoy_only")

    def __init__(
        self,
        exog_panel: pd.DataFrame,
        z_window: int = 60,
        news_fade_thresh: float = 2.0,
        phys_calm_thresh: float = 0.5,
        friction_thresh: float = 1.5,
        ovx_cap_z: float = 2.5,
        hold_bars: int = 5,
        fusion_mode: str = "separate_z",
        ais_weight: float = 0.50,
        strict_no_buoy_ffill: bool = False,
        ais_min_periods: int = 10,
    ):
        if fusion_mode not in self.VALID_FUSION_MODES:
            raise ValueError(
                f"fusion_mode must be one of {self.VALID_FUSION_MODES}, got {fusion_mode!r}"
            )
        self.exog_panel = exog_panel.copy()
        self.z_window = z_window
        self.news_fade_thresh = news_fade_thresh
        self.phys_calm_thresh = phys_calm_thresh
        self.friction_thresh = friction_thresh
        self.ovx_cap_z = ovx_cap_z
        self.hold_bars = hold_bars
        self.fusion_mode = fusion_mode
        self.ais_weight = float(np.clip(ais_weight, 0.0, 1.0))
        self.strict_no_buoy_ffill = strict_no_buoy_ffill
        self.ais_min_periods = max(2, int(ais_min_periods))

    @staticmethod
    def _rolling_z(
        series: pd.Series, window: int, min_periods: int | None = None
    ) -> pd.Series:
        min_p = min_periods if min_periods is not None else max(10, window // 3)
        mean = series.rolling(window=window, min_periods=min_p).mean()
        std = series.rolling(window=window, min_periods=min_p).std()
        return (series - mean) / std.replace(0.0, np.nan)

    def _sensor_friction_z(
        self,
        exog: pd.DataFrame,
        sog_col: str,
        dwell_col: str,
        min_periods: int | None = None,
        require_fresh_buoy: bool = False,
    ) -> pd.Series:
        if not {sog_col, dwell_col}.issubset(exog.columns):
            return pd.Series(np.nan, index=exog.index, dtype=float)
        s_raw = exog[sog_col]
        d_raw = exog[dwell_col]
        if require_fresh_buoy and "buoy_age_days" in exog.columns:
            fresh_mask = exog["buoy_age_days"].fillna(999.0) <= 0.0
            s_raw = s_raw.where(fresh_mask, np.nan)
            d_raw = d_raw.where(fresh_mask, np.nan)
        sog_z = self._rolling_z(s_raw, self.z_window, min_periods=min_periods)
        dwell_z = self._rolling_z(d_raw, self.z_window, min_periods=min_periods)
        return (-sog_z + dwell_z) / 2.0

    def _compute_phys_z(self, exog: pd.DataFrame, weather_z: pd.Series) -> pd.Series:
        buoy_z = self._sensor_friction_z(
            exog,
            "avg_sog",
            "dwell_count",
            require_fresh_buoy=self.strict_no_buoy_ffill,
        )
        ais_z = self._sensor_friction_z(
            exog, "ais_avg_sog", "ais_dwell_count", min_periods=self.ais_min_periods
        )

        if self.fusion_mode == "buoy_only":
            return pd.Series(
                np.where(buoy_z.notna(), 0.50 * weather_z + 0.50 * buoy_z, weather_z),
                index=exog.index,
                dtype=float,
            )

        if self.fusion_mode == "ais_only":
            return 0.50 * weather_z + 0.50 * ais_z

        # separate_z: standardize buoy and real AIS independently, then combine
        has_buoy = buoy_z.notna()
        has_ais = ais_z.notna()
        marine_z = pd.Series(np.nan, index=exog.index, dtype=float)
        both = has_buoy & has_ais
        marine_z.loc[both] = (1.0 - self.ais_weight) * buoy_z.loc[both] + self.ais_weight * ais_z.loc[both]
        only_buoy = has_buoy & ~has_ais
        marine_z.loc[only_buoy] = buoy_z.loc[only_buoy]
        only_ais = has_ais & ~has_buoy
        marine_z.loc[only_ais] = ais_z.loc[only_ais]

        return pd.Series(
            np.where(marine_z.notna(), 0.50 * weather_z + 0.50 * marine_z, weather_z),
            index=exog.index,
            dtype=float,
        )

    def generate_weights(self, prices: pd.DataFrame) -> pd.DataFrame:
        # Strictly align exogenous data up to prices.index (prevents any future leakage)
        idx = prices.index
        non_ais_cols = [
            c
            for c in self.exog_panel.columns
            if c not in ("ais_avg_sog", "ais_dwell_count", "buoy_age_days")
        ]
        exog = self.exog_panel[non_ais_cols].reindex(idx, method="ffill")
        for col in ("ais_avg_sog", "ais_dwell_count", "buoy_age_days"):
            if col in self.exog_panel.columns:
                exog[col] = self.exog_panel[col].reindex(idx)

        weather_z = self._rolling_z(exog["weather_raw"], self.z_window)
        news_z = self._rolling_z(exog["article_count"], self.z_window)
        ovx_z = self._rolling_z(exog["ovx"], self.z_window)
        phys_z = self._compute_phys_z(exog, weather_z)

        # Arm A: Headline-Fade (loud news, calm physical telemetry)
        # -> Long tanker (FRO) vs Short crude (USO) spread
        fade_trigger = (news_z > self.news_fade_thresh) & (phys_z < self.phys_calm_thresh)

        # Arm B: Compounding Physical Friction (news + physical stress, OVX not maxed)
        # -> Long tankers (FRO, STNG)
        friction_trigger = (
            (news_z > self.friction_thresh)
            & (phys_z > self.friction_thresh)
            & (ovx_z < self.ovx_cap_z)
        )

        # Hold active signals for `hold_bars` using strictly causal rolling max
        fade_active = fade_trigger.rolling(self.hold_bars, min_periods=1).max().astype(bool)
        friction_active = friction_trigger.rolling(self.hold_bars, min_periods=1).max().astype(bool)

        raw = pd.DataFrame(0.0, index=idx, columns=prices.columns)

        # Apply Arm A weights (dollar-neutral tanker vs crude fade)
        if "FRO" in raw.columns and "USO" in raw.columns:
            raw.loc[fade_active, "FRO"] += 0.50
            raw.loc[fade_active, "USO"] -= 0.50

        # Apply Arm B weights (directional tanker sleeve)
        tankers = [t for t in ("FRO", "STNG") if t in raw.columns]
        if tankers:
            w_each = 1.0 / len(tankers)
            for t in tankers:
                raw.loc[friction_active, t] += w_each

        # Normalize gross exposure <= 1.0 to stay within [-1, 1] engine bounds
        gross = raw.abs().sum(axis=1)
        scale = gross.where(gross > 1.0, 1.0)
        weights = raw.div(scale, axis=0).fillna(0.0)
        return weights
