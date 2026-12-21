"""Frozen V7.2 constants."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASH_HAIRCUT = 0.005
START_NAV = 100_000.0
EQUITY_COST_BPS = 15.0
ETF_COST_BPS = 5.0
BOOTSTRAP_DRAWS = 5000
BOOTSTRAP_SEED = 42
