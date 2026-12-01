"""Strategy plug-in interface and reference causal example strategy."""

from abc import ABC, abstractmethod

import numpy as np
import pandas as pd


class BaseStrategy(ABC):
    """
    Abstract base class for quantitative allocation strategies.

    Subclasses must implement `generate_weights(prices)`, returning target
    portfolio weights indexed by decision timestamps. To preserve causality,
    weights at timestamp `t` must depend strictly on `prices.loc[:t]`.
    """

    name: str = "BaseStrategy"

    @abstractmethod
    def generate_weights(self, prices: pd.DataFrame) -> pd.DataFrame:
        """Compute target portfolio weights for each decision bar."""


class ExampleSMACrossoverStrategy(BaseStrategy):
    """
    Reference causal multi-asset trend strategy with inverse-volatility sizing.

    For each asset:
      - Computes fast and slow backward-looking simple moving averages.
      - Allocates positive weight when fast_sma > slow_sma (and negative weight
        when fast_sma < slow_sma if `long_only=False`).
      - Scales active weights by inverse trailing volatility and normalizes
        each bar so total gross exposure does not exceed 1.0.
    """

    def __init__(
        self,
        fast_window: int = 10,
        slow_window: int = 30,
        vol_window: int = 20,
        long_only: bool = True,
    ):
        if fast_window >= slow_window:
            raise ValueError("fast_window must be strictly less than slow_window.")
        self.fast_window = fast_window
        self.slow_window = slow_window
        self.vol_window = vol_window
        self.long_only = long_only
        self.name = f"SMA({fast_window}/{slow_window})_InvVol"

    def generate_weights(self, prices: pd.DataFrame) -> pd.DataFrame:
        fast_sma = prices.rolling(
            window=self.fast_window, min_periods=self.fast_window
        ).mean()
        slow_sma = prices.rolling(
            window=self.slow_window, min_periods=self.slow_window
        ).mean()

        returns = prices.pct_change()
        rolling_vol = (
            returns.rolling(window=self.vol_window, min_periods=max(5, self.vol_window // 2))
            .std()
            .replace(0.0, np.nan)
        )
        inv_vol = (1.0 / rolling_vol).replace([np.inf, -np.inf], np.nan).fillna(0.0)

        direction = pd.DataFrame(0.0, index=prices.index, columns=prices.columns)
        direction[fast_sma > slow_sma] = 1.0
        if not self.long_only:
            direction[fast_sma < slow_sma] = -1.0

        raw_weights = direction * inv_vol
        gross = raw_weights.abs().sum(axis=1)
        scale = np.where(gross > 0.0, 1.0 / gross, 0.0)
        weights = raw_weights.mul(scale, axis=0)

        # Drop warm-up rows prior to slow SMA availability
        valid_mask = slow_sma.notna().all(axis=1)
        return weights.loc[valid_mask].astype(float)
