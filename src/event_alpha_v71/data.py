"""Read-only loaders for frozen caches and the defensive ETF history."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from src.event_alpha_v71.config import ETF_CACHE, ETF_UNIVERSE, ROOT

CACHE_HASHES = {
    ROOT / "outputs/event_alpha/ohlcv_2016_2026.parquet": "7517942a30d79f4d1ed33911611b21e3a06fe245ff4f19ad12a6a737071a6ebf",
    ROOT / "outputs/event_alpha/sec_form4_purchases_2016_2026.parquet": "934746fea4fa47f52a57f69b3e21ab16938c6f383a341363bb33a8dab68ba560",
    ROOT / "outputs/event_alpha_v5/universe_sp500.csv": "89bc4ee4de4e2c5794f7face23e2e3818a3ec9ecfae02d5ed9aaa5485f238de5",
    ROOT / "outputs/event_alpha_v5/ohlcv_sp500_2016_2026.parquet": "93e5ca9649f2727cf3f1d5ba816bef04d16fe105256a0b248052229323b91cf7",
    ROOT / "outputs/event_alpha_v5/sec_form4_purchases.parquet": "d76efe605f46c35ab51ae8d69d035b761f42bf50ca9facbd2b9cb6a2642750d1",
    ROOT / "outputs/event_alpha_v5/earnings_8k.parquet": "1496a271624b2418c914b35e4a6fd070dccc0bd1857d2bd0ef53c889f1287d28",
    ETF_CACHE: "f6dbb4563ef33b259fbf1f737aba16083a26bbf6cdbfe3713a7fdd9b1dfd0dce",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_cache_hashes() -> dict[str, str]:
    observed = {}
    for path, expected in CACHE_HASHES.items():
        if not path.is_file():
            raise FileNotFoundError(path)
        got = sha256(path)
        if got != expected:
            raise ValueError(f"Cache hash changed: {path}")
        observed[str(path)] = got
    return observed


def load_full_etf_history(cache_path: Path | str = ETF_CACHE) -> tuple[pd.DataFrame, pd.DataFrame]:
    cache_path = Path(cache_path)
    if not cache_path.exists():
        raise FileNotFoundError(cache_path)
    raw = pd.read_parquet(cache_path).copy()
    raw.index = pd.to_datetime(raw.index).tz_localize(None).normalize()
    raw = raw.sort_index()
    if raw.index.has_duplicates:
        raise ValueError("Duplicate ETF dates")
    tickers = ETF_UNIVERSE + ["SPY"]
    opens = pd.DataFrame({ticker: raw[f"open_{ticker}"] for ticker in tickers}).astype("float64")
    closes = pd.DataFrame({ticker: raw[f"close_{ticker}"] for ticker in tickers}).astype("float64")
    if opens.isna().any().any() or closes.isna().any().any():
        raise ValueError("ETF history contains missing prices")
    return opens, closes
