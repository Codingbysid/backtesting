"""Configuration for the zero-lookahead backtesting framework."""

from dataclasses import dataclass
from typing import Tuple


@dataclass(frozen=True)
class BacktestConfig:
    """Immutable configuration for backtesting, validation, and risk controls."""

    tickers: Tuple[str, ...] = ("SPY", "QQQ", "TLT")
    benchmark_ticker: str = "SPY"
    start_date: str = "2016-01-01"
    end_date: str = "2026-11-30"
    frequency: str = "W-FRI"
    periods_per_year: int = 52

    tx_cost_bps: float = 10.0
    oos_split_ratio: float = 0.60
    n_permutations: int = 1000
    n_splits: int = 4
    purge_bars: int = 4
    embargo_bars: int = 2
    random_seed: int = 42
