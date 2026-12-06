"""Synthetic dry run for the paper account. Does not touch data/ or logs/."""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

import scripts.paper_trade_us_gulf as pt


def build_synthetic_inputs(tmp_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Eighteen deterministic trading days:
    warmup, a headline-fade trigger on bar 11, a five-bar hold, then two missing buoy prints.
    """
    del tmp_dir
    dates = pd.bdate_range("2026-11-02", periods=18)
    rng = np.random.default_rng(42)
    ret_fro = rng.normal(0.002, 0.012, size=len(dates))
    ret_stng = rng.normal(0.001, 0.011, size=len(dates))
    ret_uso = rng.normal(-0.001, 0.010, size=len(dates))
    ret_fro[11:16] = 0.008
    ret_uso[11:16] = -0.007

    rows = {}
    px_fro, px_stng, px_uso = 18.0, 52.0, 74.0
    for i, day in enumerate(dates):
        rows[day] = {
            "open_FRO": px_fro,
            "close_FRO": px_fro * (1.0 + 0.5 * ret_fro[i]),
            "open_STNG": px_stng,
            "close_STNG": px_stng * (1.0 + 0.5 * ret_stng[i]),
            "open_USO": px_uso,
            "close_USO": px_uso * (1.0 + 0.5 * ret_uso[i]),
        }
        px_fro *= 1.0 + ret_fro[i]
        px_stng *= 1.0 + ret_stng[i]
        px_uso *= 1.0 + ret_uso[i]

    ohlcv = pd.DataFrame.from_dict(rows, orient="index")
    ohlcv.index.name = "date"

    buoy_z = np.linspace(-0.4, 0.6, len(dates))
    buoy_z[-2:] = np.nan
    buoy = pd.DataFrame({"buoy_phys_z": buoy_z}, index=dates)
    buoy.index.name = "date"

    news_z = np.full(len(dates), 0.2)
    news_z[11] = 2.40
    news = pd.DataFrame({"news_z": news_z}, index=dates)
    news.index.name = "date"
    return ohlcv, buoy, news


def run_dry_run() -> None:
    tmp_path = Path(tempfile.mkdtemp(prefix="gulf_paper_dry_run_"))
    saved = {
        "DB_PATH": pt.DB_PATH,
        "MARKET_CACHE_CSV": pt.MARKET_CACHE_CSV,
        "BUOY_INPUT_PATH": pt.BUOY_INPUT_PATH,
        "NEWS_INPUT_PATH": pt.NEWS_INPUT_PATH,
        "LOG_DIR": pt.LOG_DIR,
        "STATUS_MD": pt.STATUS_MD,
        "fetch_live_ohlcv": pt.fetch_live_ohlcv,
    }
    try:
        pt.DB_PATH = tmp_path / "data" / "paper_trading.db"
        pt.MARKET_CACHE_CSV = tmp_path / "data" / "market_ohlcv_gulf.csv"
        pt.BUOY_INPUT_PATH = tmp_path / "data" / "us_gulf_buoy_daily.parquet"
        pt.NEWS_INPUT_PATH = tmp_path / "data" / "us_gulf_news_daily.parquet"
        pt.LOG_DIR = tmp_path / "logs"
        pt.STATUS_MD = tmp_path / "reports" / "paper_status.md"

        ohlcv, buoy, news = build_synthetic_inputs(tmp_path)
        pt.MARKET_CACHE_CSV.parent.mkdir(parents=True, exist_ok=True)
        ohlcv.to_csv(pt.MARKET_CACHE_CSV)
        buoy.to_parquet(pt.BUOY_INPUT_PATH)
        news.to_parquet(pt.NEWS_INPUT_PATH)
        pt.fetch_live_ohlcv = lambda start_date="2024-01-01", lookback_days=120: ohlcv.copy()

        pt.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(pt.DB_PATH) as conn:
            pt.init_db(conn)
            pt.run_cycle(conn)
            count_first = conn.execute("SELECT COUNT(*) FROM daily_nav").fetchone()[0]
            exec_first = conn.execute("SELECT COUNT(*) FROM executions").fetchone()[0]

            pt.run_cycle(conn)
            count_second = conn.execute("SELECT COUNT(*) FROM daily_nav").fetchone()[0]
            exec_second = conn.execute("SELECT COUNT(*) FROM executions").fetchone()[0]

            nav_df = pd.read_sql_query("SELECT * FROM daily_nav ORDER BY date", conn)
            sig_df = pd.read_sql_query("SELECT * FROM daily_signals ORDER BY signal_date", conn)
            exec_df = pd.read_sql_query("SELECT * FROM executions ORDER BY exec_date, ticker", conn)

        assert count_first == count_second and count_first > 0, "Expected non-empty idempotent daily_nav rows."
        assert exec_first == exec_second and exec_first > 0, "Expected non-empty idempotent execution rows."
        assert (pt.LOG_DIR / "paper_daily_nav.csv").exists(), "Missing paper_daily_nav.csv"
        assert (pt.LOG_DIR / "paper_executions.csv").exists(), "Missing paper_executions.csv"
        assert (pt.LOG_DIR / "paper_daily_signals.csv").exists(), "Missing paper_daily_signals.csv"
        assert pt.STATUS_MD.exists(), "Missing paper_status.md"

        fade = sig_df.loc[sig_df["regime"] == "HEADLINE_FADE"]
        assert len(fade) == 5, f"Expected a 5-bar headline fade, found {len(fade)}"
        assert float(fade.iloc[0]["target_w_FRO"]) == 0.5
        assert float(fade.iloc[0]["target_w_USO"]) == -0.5

        csv_nav = pd.read_csv(pt.LOG_DIR / "paper_daily_nav.csv")
        assert len(csv_nav) == len(nav_df), "CSV row count mismatch with SQLite daily_nav."
        assert np.isclose(csv_nav["nav"].iloc[-1], nav_df["nav"].iloc[-1]), "CSV final NAV mismatch."

        print("DRY-RUN PASSED")
        print(f"Sandbox dir     : {tmp_path}")
        print(f"Settled NAV bars: {len(nav_df)} | Final NAV: ${nav_df['nav'].iloc[-1]:,.2f}")
        print(f"Signal rows     : {len(sig_df)} | Execution rows: {len(exec_df)}")
        print("\n--- Generated paper_status.md ---")
        print(pt.STATUS_MD.read_text())
    finally:
        pt.DB_PATH = saved["DB_PATH"]
        pt.MARKET_CACHE_CSV = saved["MARKET_CACHE_CSV"]
        pt.BUOY_INPUT_PATH = saved["BUOY_INPUT_PATH"]
        pt.NEWS_INPUT_PATH = saved["NEWS_INPUT_PATH"]
        pt.LOG_DIR = saved["LOG_DIR"]
        pt.STATUS_MD = saved["STATUS_MD"]
        pt.fetch_live_ohlcv = saved["fetch_live_ohlcv"]
        shutil.rmtree(tmp_path, ignore_errors=True)


if __name__ == "__main__":
    run_dry_run()
