"""Frozen V7.1 accounting constants."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ETF_CACHE = ROOT / "outputs" / "event_v7" / "etf_ohlcv.parquet"
RATE_CACHE = ROOT / "outputs" / "event_v71" / "DTB3.csv"

ETF_UNIVERSE = ["TLT", "IEF", "GLD", "DBC", "UUP"]
EQUITY_COST_BPS = 15.0
ETF_COST_BPS = 5.0
VOL_TARGET = 0.08
MOM_LOOKBACK = 126
VOL_LOOKBACK = 63
START_NAV = 100_000.0
CASH_HAIRCUT = 0.005
BOOTSTRAP_DRAWS = 5000
BOOTSTRAP_SEED = 42
