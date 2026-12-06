"""
Standalone US Gulf buoy-only paper account. No broker.

Each run recomputes the whole signal path from the buoy and news tables, then
settles any close whose entry open and exit open are both known. Re-running the
same day replaces those rows instead of decrementing the hold again.

A signal on trading day t is filled at the next open and earns the move from
that open to the following open. Slippage is 25 bps on FRO and STNG and 5 bps
on USO.

If `data/us_gulf_buoy_daily.parquet` and `data/us_gulf_news_daily.parquet` are
absent, the runner builds `buoy_phys_z` and `news_z` from the cached OSINT panel
with the same 60-day rolling scores the backtest uses. The gates below are then
applied to those scores.

Schedule after the US cash close (21:30 UTC, which is 03:00 IST the next morning):

    0 3 * * 2-6 cd "/Users/siddharthgupta/Downloads/Documents/word qaunt" && /usr/local/bin/python3.13 scripts/paper_trade_us_gulf.py --mode run >> logs/paper_cron.log 2>&1
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import numpy as np
import pandas as pd

try:
    import yfinance as yf
except ImportError:
    yf = None

DB_PATH = Path("data/paper_trading.db")
MARKET_CACHE_CSV = Path("data/market_ohlcv_gulf.csv")
BUOY_INPUT_PATH = Path("data/us_gulf_buoy_daily.parquet")
NEWS_INPUT_PATH = Path("data/us_gulf_news_daily.parquet")
LOG_DIR = Path("logs")
STATUS_MD = Path("reports/paper_status.md")

TICKERS = ["FRO", "STNG", "USO"]
SLIPPAGE_BPS = {"FRO": 25.0, "STNG": 25.0, "USO": 5.0}
INITIAL_CAPITAL = 100_000.0

MAX_BUOY_STALENESS_DAYS = 3
WARMUP_PERIODS = 10
NEWS_FADE_THRESH = 2.0
BUOY_GATE_THRESH = 1.5
HOLD_BARS = 5

SCHEDULE_NOTE = """
## Schedule

AWS runs this after the US cash close, at 21:35 UTC Monday through Friday.
That is 03:05 IST the next morning, Tuesday through Saturday.
The laptop does not need to be on.
""".strip()


def init_db(conn: sqlite3.Connection) -> None:
    exec_cols = [row[1] for row in conn.execute("PRAGMA table_info(executions)").fetchall()]
    nav_cols = [row[1] for row in conn.execute("PRAGMA table_info(daily_nav)").fetchall()]
    if "side" in exec_cols or "cumulative_sr" in nav_cols or "cost_dollars" in exec_cols:
        conn.executescript(
            """
            DROP TABLE IF EXISTS executions;
            DROP TABLE IF EXISTS daily_nav;
            DROP TABLE IF EXISTS daily_signals;
            DROP TABLE IF EXISTS paper_meta;
            """
        )
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS daily_signals (
            signal_date TEXT PRIMARY KEY,
            run_ts_utc TEXT NOT NULL,
            buoy_phys_z REAL,
            buoy_staleness_days INTEGER,
            news_z REAL,
            regime TEXT NOT NULL,
            hold_bars_remaining INTEGER NOT NULL,
            target_w_FRO REAL NOT NULL,
            target_w_STNG REAL NOT NULL,
            target_w_USO REAL NOT NULL,
            notes TEXT
        );

        CREATE TABLE IF NOT EXISTS executions (
            exec_id TEXT PRIMARY KEY,
            exec_date TEXT NOT NULL,
            signal_date TEXT NOT NULL,
            ticker TEXT NOT NULL,
            prev_weight REAL NOT NULL,
            new_weight REAL NOT NULL,
            delta_weight REAL NOT NULL,
            fill_open_price REAL NOT NULL,
            slippage_bps REAL NOT NULL,
            cost_ret REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS daily_nav (
            date TEXT PRIMARY KEY,
            w_FRO REAL NOT NULL,
            w_STNG REAL NOT NULL,
            w_USO REAL NOT NULL,
            gross_ret REAL NOT NULL,
            cost_ret REAL NOT NULL,
            net_ret REAL NOT NULL,
            nav REAL NOT NULL,
            peak_nav REAL NOT NULL,
            drawdown_pct REAL NOT NULL
        );
        """
    )
    conn.commit()


def _naive_index(index: pd.Index) -> pd.DatetimeIndex:
    idx = pd.to_datetime(index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_convert("UTC").tz_localize(None)
    return pd.DatetimeIndex(idx).normalize()


def _load_table(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    if path.suffix == ".parquet":
        df = pd.read_parquet(path)
    else:
        df = pd.read_csv(path)
    if isinstance(df.index, pd.DatetimeIndex):
        df = df.copy()
        df.index = _naive_index(df.index)
        return df[~df.index.duplicated(keep="last")].sort_index()
    date_col = "date" if "date" in df.columns else df.columns[0]
    df[date_col] = pd.to_datetime(df[date_col]).dt.tz_localize(None)
    return df.sort_values(date_col).drop_duplicates(subset=[date_col], keep="last").set_index(date_col)


def fetch_live_ohlcv(start_date: str = "2024-01-01", lookback_days: int = 120) -> pd.DataFrame:
    """Fetch Open/Close for FRO, STNG, and USO, and merge them into the local cache."""
    cached = pd.DataFrame()
    if MARKET_CACHE_CSV.exists():
        cached = pd.read_csv(MARKET_CACHE_CSV, index_col=0, parse_dates=True)
        cached.index = _naive_index(cached.index)
        cached = cached[~cached.index.duplicated(keep="last")].sort_index()

    fetch_start = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    if not cached.empty:
        last_cached = cached.index.max()
        fetch_start = max(start_date, (last_cached - timedelta(days=7)).strftime("%Y-%m-%d"))
    else:
        fetch_start = start_date

    fresh = pd.DataFrame()
    if yf is not None:
        try:
            raw = yf.download(TICKERS, start=fetch_start, auto_adjust=True, progress=False)
        except Exception as exc:
            print(f"[Paper] yfinance failed ({type(exc).__name__}: {exc}). Using the market cache.")
            raw = pd.DataFrame()
        if raw is not None and not raw.empty:
            frames = []
            for ticker in TICKERS:
                sub = pd.DataFrame(index=raw.index)
                if isinstance(raw.columns, pd.MultiIndex):
                    sub[f"open_{ticker}"] = raw["Open"][ticker]
                    sub[f"close_{ticker}"] = raw["Close"][ticker]
                else:
                    sub[f"open_{ticker}"] = raw["Open"]
                    sub[f"close_{ticker}"] = raw["Close"]
                frames.append(sub)
            fresh = pd.concat(frames, axis=1)
            fresh.index = _naive_index(fresh.index)
            # Drop an unfinished session. 21:30 UTC is after both the EST and EDT closes.
            now = datetime.now(timezone.utc)
            if len(fresh.index) and fresh.index[-1].date() == now.date() and (now.hour, now.minute) < (21, 30):
                fresh = fresh.iloc[:-1]

    if not fresh.empty:
        combined = pd.concat([cached, fresh]) if not cached.empty else fresh
        combined = combined[~combined.index.duplicated(keep="last")].sort_index()
        MARKET_CACHE_CSV.parent.mkdir(parents=True, exist_ok=True)
        combined.to_csv(MARKET_CACHE_CSV)
        return combined
    if cached.empty:
        raise RuntimeError(
            "No live market data available (yfinance missing and no cache at data/market_ohlcv_gulf.csv)."
        )
    return cached


def compute_buoy_and_news_scores(buoy_df: pd.DataFrame, news_df: pd.DataFrame) -> pd.DataFrame:
    """
    Build buoy_phys_z, its age in bars, and news_z.

    A provided `buoy_phys_z` or `news_z` column is used as-is. Otherwise the score
    is a rolling z-score of the raw sensor or news column. Buoy values are not
    carried more than MAX_BUOY_STALENESS_DAYS bars past the last real print.
    """
    base_idx = buoy_df.index.union(news_df.index).sort_values()
    out = pd.DataFrame(index=base_idx)

    if not buoy_df.empty:
        aligned = buoy_df.reindex(base_idx)
        if "buoy_phys_z" in aligned.columns:
            buoy_z = aligned["buoy_phys_z"].astype(float)
        elif {"sog_z", "dwell_z"}.issubset(aligned.columns):
            buoy_z = (-aligned["sog_z"] + aligned["dwell_z"]) / 2.0
        else:
            sog = aligned.get("mean_sog", aligned.iloc[:, 0]).astype(float)
            dwell = aligned.get("stopped_ratio", aligned.iloc[:, -1]).astype(float)
            sog_z = (sog - sog.rolling(WARMUP_PERIODS, min_periods=WARMUP_PERIODS).mean()) / (
                sog.rolling(WARMUP_PERIODS, min_periods=WARMUP_PERIODS).std(ddof=1) + 1e-9
            )
            dwell_z = (dwell - dwell.rolling(WARMUP_PERIODS, min_periods=WARMUP_PERIODS).mean()) / (
                dwell.rolling(WARMUP_PERIODS, min_periods=WARMUP_PERIODS).std(ddof=1) + 1e-9
            )
            buoy_z = (-sog_z + dwell_z) / 2.0

        observed = buoy_z.notna().to_numpy()
        positions = np.arange(len(base_idx))
        last_pos = pd.Series(np.where(observed, positions, -1), index=base_idx).cummax().to_numpy()
        staleness = np.where(last_pos >= 0, positions - last_pos, 999)
        filled = buoy_z.ffill()
        out["buoy_phys_z"] = pd.Series(
            np.where(staleness <= MAX_BUOY_STALENESS_DAYS, filled.to_numpy(), np.nan),
            index=base_idx,
        )
        out["buoy_staleness_days"] = pd.Series(staleness, index=base_idx)
    else:
        out["buoy_phys_z"] = np.nan
        out["buoy_staleness_days"] = 999

    if not news_df.empty:
        aligned = news_df.reindex(base_idx)
        if "news_z" in aligned.columns:
            out["news_z"] = aligned["news_z"].astype(float)
        else:
            raw = aligned.iloc[:, 0].astype(float)
            out["news_z"] = (raw - raw.rolling(WARMUP_PERIODS, min_periods=WARMUP_PERIODS).mean()) / (
                raw.rolling(WARMUP_PERIODS, min_periods=WARMUP_PERIODS).std(ddof=1) + 1e-9
            )
    else:
        out["news_z"] = 0.0

    return out


def evaluate_promoted_signal(
    signals_df: pd.DataFrame,
    active_regime: str,
    hold_left: int,
) -> tuple[str, int, dict[str, float], float | None, int, float, str]:
    """Decide the sleeve for the last row, continuing a hold when one is already open."""
    latest_dt = signals_df.index[-1]
    row = signals_df.iloc[-1]
    buoy_z = None if pd.isna(row["buoy_phys_z"]) else float(row["buoy_phys_z"])
    staleness = int(row["buoy_staleness_days"])
    news_z = 0.0 if pd.isna(row["news_z"]) else float(row["news_z"])

    if hold_left > 0 and active_regime in ("FRICTION_SLEEVE", "HEADLINE_FADE"):
        remaining = hold_left - 1
        if active_regime == "FRICTION_SLEEVE":
            weights = {"FRO": 0.50, "STNG": 0.50, "USO": 0.00}
        else:
            weights = {"FRO": 0.50, "STNG": 0.00, "USO": -0.50}
        return (
            active_regime,
            remaining,
            weights,
            buoy_z,
            staleness,
            news_z,
            f"Holding {active_regime} ({remaining} bars left after today)",
        )

    if len(signals_df) < WARMUP_PERIODS or buoy_z is None or staleness > MAX_BUOY_STALENESS_DAYS:
        reason = (
            f"Stale buoy ({staleness}d > {MAX_BUOY_STALENESS_DAYS}d)"
            if staleness > MAX_BUOY_STALENESS_DAYS
            else "Warmup or missing buoy z"
        )
        return "FLAT", 0, {"FRO": 0.0, "STNG": 0.0, "USO": 0.0}, buoy_z, staleness, news_z, reason

    if buoy_z >= BUOY_GATE_THRESH and news_z >= 1.5:
        return (
            "FRICTION_SLEEVE",
            HOLD_BARS - 1,
            {"FRO": 0.50, "STNG": 0.50, "USO": 0.00},
            buoy_z,
            staleness,
            news_z,
            f"Triggered FRICTION_SLEEVE on {latest_dt.date()} (buoy_phys_z={buoy_z:.2f}, news_z={news_z:.2f})",
        )
    if news_z >= NEWS_FADE_THRESH:
        return (
            "HEADLINE_FADE",
            HOLD_BARS - 1,
            {"FRO": 0.50, "STNG": 0.00, "USO": -0.50},
            buoy_z,
            staleness,
            news_z,
            f"Triggered HEADLINE_FADE on {latest_dt.date()} (news_z={news_z:.2f}, buoy_phys_z={buoy_z:.2f})",
        )
    return (
        "FLAT",
        0,
        {"FRO": 0.0, "STNG": 0.0, "USO": 0.0},
        buoy_z,
        staleness,
        news_z,
        f"No gate triggered on {latest_dt.date()} (buoy_phys_z={buoy_z:.2f}, news_z={news_z:.2f})",
    )


def walk_signals(signals_df: pd.DataFrame) -> list[tuple]:
    """Replay every bar from a flat book so a second run does not shorten the hold."""
    regime = "FLAT"
    hold_left = 0
    rows = []
    for stamp in signals_df.index:
        regime, hold_left, weights, buoy_z, staleness, news_z, notes = evaluate_promoted_signal(
            signals_df.loc[:stamp],
            regime,
            hold_left,
        )
        rows.append(
            (
                pd.Timestamp(stamp).strftime("%Y-%m-%d"),
                datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                buoy_z,
                staleness,
                news_z,
                regime,
                hold_left,
                weights["FRO"],
                weights["STNG"],
                weights["USO"],
                notes,
            )
        )
    return rows


def settle_pending_bars(conn: sqlite3.Connection, ohlcv_df: pd.DataFrame) -> None:
    """
    Book a signal once the open after the fill is known.

    Signal on trading index i enters at i+1 and exits at i+2. The booked return
    is open[i+2] / open[i+1] - 1. A bar is left unsettled until that exit open
    exists, so a same-day open-to-close mark cannot freeze in the book.
    """
    trading_dates = list(ohlcv_df.index)
    date_to_pos = {pd.Timestamp(day).normalize(): i for i, day in enumerate(trading_dates)}
    pending = conn.execute(
        """
        SELECT signal_date, target_w_FRO, target_w_STNG, target_w_USO
        FROM daily_signals
        ORDER BY signal_date ASC
        """
    ).fetchall()

    for sig_date_str, w_fro, w_stng, w_uso in pending:
        sig_dt = pd.Timestamp(sig_date_str).normalize()
        if sig_dt not in date_to_pos:
            continue
        pos = date_to_pos[sig_dt]
        if pos + 2 >= len(trading_dates):
            continue
        exec_dt = pd.Timestamp(trading_dates[pos + 1]).normalize()
        exit_dt = pd.Timestamp(trading_dates[pos + 2]).normalize()
        exec_date_str = exec_dt.strftime("%Y-%m-%d")
        if conn.execute("SELECT 1 FROM daily_nav WHERE date = ?", (exec_date_str,)).fetchone():
            continue

        open_prices = {t: float(ohlcv_df.loc[exec_dt, f"open_{t}"]) for t in TICKERS}
        if any(not np.isfinite(price) or price <= 0 for price in open_prices.values()):
            continue
        rets = {
            t: float(ohlcv_df.loc[exit_dt, f"open_{t}"] / ohlcv_df.loc[exec_dt, f"open_{t}"] - 1.0)
            for t in TICKERS
        }
        prev = conn.execute(
            "SELECT w_FRO, w_STNG, w_USO, nav, peak_nav FROM daily_nav WHERE date < ? ORDER BY date DESC LIMIT 1",
            (exec_date_str,),
        ).fetchone()
        if prev is None:
            prev_weights = {t: 0.0 for t in TICKERS}
            prev_nav = INITIAL_CAPITAL
            prev_peak = INITIAL_CAPITAL
        else:
            prev_weights = {"FRO": float(prev[0]), "STNG": float(prev[1]), "USO": float(prev[2])}
            prev_nav = float(prev[3])
            prev_peak = float(prev[4])

        target = {"FRO": float(w_fro), "STNG": float(w_stng), "USO": float(w_uso)}
        total_cost = 0.0
        for ticker in TICKERS:
            delta = target[ticker] - prev_weights[ticker]
            if abs(delta) <= 1e-9:
                continue
            cost_ret = abs(delta) * SLIPPAGE_BPS[ticker] * 1e-4
            total_cost += cost_ret
            conn.execute(
                """
                INSERT OR REPLACE INTO executions (
                    exec_id, exec_date, signal_date, ticker, prev_weight, new_weight,
                    delta_weight, fill_open_price, slippage_bps, cost_ret
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"{exec_date_str}_{ticker}",
                    exec_date_str,
                    sig_date_str,
                    ticker,
                    prev_weights[ticker],
                    target[ticker],
                    delta,
                    open_prices[ticker],
                    SLIPPAGE_BPS[ticker],
                    cost_ret,
                ),
            )

        gross = sum(target[t] * rets[t] for t in TICKERS)
        net = gross - total_cost
        nav = prev_nav * (1.0 + net)
        peak = max(prev_peak, nav)
        conn.execute(
            """
            INSERT OR REPLACE INTO daily_nav (
                date, w_FRO, w_STNG, w_USO, gross_ret, cost_ret, net_ret, nav, peak_nav, drawdown_pct
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                exec_date_str,
                target["FRO"],
                target["STNG"],
                target["USO"],
                gross,
                total_cost,
                net,
                nav,
                peak,
                (nav / peak) - 1.0,
            ),
        )
    conn.commit()


def export_logs(conn: sqlite3.Connection) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    STATUS_MD.parent.mkdir(parents=True, exist_ok=True)

    nav_df = pd.read_sql_query("SELECT * FROM daily_nav ORDER BY date", conn)
    exec_df = pd.read_sql_query("SELECT * FROM executions ORDER BY exec_date, ticker", conn)
    sig_df = pd.read_sql_query("SELECT * FROM daily_signals ORDER BY signal_date", conn)

    nav_df.to_csv(LOG_DIR / "paper_daily_nav.csv", index=False)
    exec_df.to_csv(LOG_DIR / "paper_executions.csv", index=False)
    sig_df.to_csv(LOG_DIR / "paper_daily_signals.csv", index=False)

    if nav_df.empty:
        STATUS_MD.write_text("# US Gulf Paper Trading Status\n\nNo settled bars yet.\n\n" + SCHEDULE_NOTE + "\n")
        return

    returns = nav_df["net_ret"]
    live_sr = (
        float((returns.mean() / returns.std(ddof=1)) * np.sqrt(252))
        if len(returns) > 1 and returns.std(ddof=1) > 0
        else 0.0
    )
    latest = nav_df.iloc[-1]
    latest_sig = sig_df.iloc[-1] if not sig_df.empty else None
    lines = [
        "# US Gulf Paper Trading Status (`buoy_only`)",
        f"- **Updated (UTC):** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Settled Bars:** {len(nav_df)} (`{nav_df['date'].iloc[0]}` -> `{latest['date']}`)",
        f"- **NAV:** ${latest['nav']:,.2f} (Cum Ret: {(latest['nav'] / INITIAL_CAPITAL - 1.0):+.2%})",
        f"- **Live Paper Sharpe:** {live_sr:.2f} (OOS Backtest Ref: 1.63 at a flat 10 bps)",
        f"- **Max Drawdown:** {nav_df['drawdown_pct'].min():.2%} (Current: {latest['drawdown_pct']:.2%})",
    ]
    if latest_sig is not None:
        buoy_txt = "N/A" if pd.isna(latest_sig["buoy_phys_z"]) else f"{float(latest_sig['buoy_phys_z']):.2f}"
        news_txt = "N/A" if pd.isna(latest_sig["news_z"]) else f"{float(latest_sig['news_z']):.2f}"
        lines.extend(
            [
                "",
                "## Latest Signal (Next-Open Target)",
                f"- **Signal Date:** `{latest_sig['signal_date']}` | **Regime:** `{latest_sig['regime']}` | **Hold Bars Left:** {latest_sig['hold_bars_remaining']}",
                f"- **Buoy Physical z:** {buoy_txt} (staleness: {latest_sig['buoy_staleness_days']}d) | **News z:** {news_txt}",
                f"- **Target Weights:** `FRO`={latest_sig['target_w_FRO']:+.2f}, `STNG`={latest_sig['target_w_STNG']:+.2f}, `USO`={latest_sig['target_w_USO']:+.2f}",
                f"- **Note:** {latest_sig['notes']}",
            ]
        )
    lines.extend(["", SCHEDULE_NOTE, ""])
    STATUS_MD.write_text("\n".join(lines))


def _scores_from_osint(trading_index: pd.DatetimeIndex) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build buoy_phys_z and news_z from the cached OSINT panel, refreshing missing tail days live."""
    from src.ccfa_strategy import CCFAStrategy
    from src.data.osint_data import load_osint_panel, refresh_osint_panel_tail

    end = pd.Timestamp(trading_index.max()).strftime("%Y-%m-%d")
    cache_path = "outputs/osint_us_gulf_5y.parquet"
    panel = load_osint_panel(
        region="us_gulf",
        start_date="2021-12-01",
        end_date=end,
        ais_csv="data/noaa_gulf_ais_5y.csv",
        real_ais_path=None,
        max_buoy_staleness_days=MAX_BUOY_STALENESS_DAYS,
        cache_path=cache_path,
        force_refresh=False,
    )
    panel = refresh_osint_panel_tail(
        panel=panel,
        region="us_gulf",
        end_date=end,
        max_buoy_staleness_days=MAX_BUOY_STALENESS_DAYS,
        cache_path=cache_path,
    )
    latest_age = (
        panel["buoy_age_days"].iloc[-1]
        if "buoy_age_days" in panel.columns and not panel.empty
        else float("nan")
    )
    print(f"[Paper] OSINT panel aligned through {panel.index.max().date()} (latest buoy_age_days={latest_age}).")
    strat = CCFAStrategy(
        exog_panel=panel,
        z_window=60,
        news_fade_thresh=NEWS_FADE_THRESH,
        hold_bars=HOLD_BARS,
        fusion_mode="buoy_only",
        strict_no_buoy_ffill=True,
        ais_min_periods=WARMUP_PERIODS,
    )
    prices = pd.DataFrame(1.0, index=trading_index, columns=TICKERS)
    keep = [c for c in panel.columns if c not in ("ais_avg_sog", "ais_dwell_count", "buoy_age_days")]
    exog = panel[keep].reindex(prices.index, method="ffill")
    if "buoy_age_days" in panel.columns:
        exog["buoy_age_days"] = panel["buoy_age_days"].reindex(prices.index)
    weather_z = strat._rolling_z(exog["weather_raw"], strat.z_window)
    news_z = strat._rolling_z(exog["article_count"], strat.z_window)
    phys_z = strat._compute_phys_z(exog, weather_z)
    buoy = pd.DataFrame({"buoy_phys_z": phys_z})
    news = pd.DataFrame({"news_z": news_z})
    print("[Paper] Buoy and news parquet inputs were absent. Using buoy_phys_z and news_z from the cached OSINT panel.")
    return buoy, news


def load_buoy_and_news(trading_index: pd.DatetimeIndex) -> tuple[pd.DataFrame, pd.DataFrame]:
    buoy = _load_table(BUOY_INPUT_PATH)
    news = _load_table(NEWS_INPUT_PATH)
    if not buoy.empty and not news.empty:
        return buoy, news
    try:
        return _scores_from_osint(trading_index)
    except Exception as exc:
        print(f"[Paper] OSINT fallback failed ({type(exc).__name__}: {exc}). Signals will stay flat.")
        return buoy, news


def run_cycle(conn: sqlite3.Connection) -> None:
    ohlcv = fetch_live_ohlcv()
    ohlcv.index = _naive_index(ohlcv.index)
    ohlcv = ohlcv[~ohlcv.index.duplicated(keep="last")].sort_index()
    buoy, news = load_buoy_and_news(ohlcv.index)
    if not buoy.empty:
        buoy = buoy.copy()
        buoy.index = _naive_index(buoy.index)
    if not news.empty:
        news = news.copy()
        news.index = _naive_index(news.index)
    buoy = buoy.reindex(ohlcv.index) if not buoy.empty else pd.DataFrame(index=ohlcv.index)
    news = news.reindex(ohlcv.index) if not news.empty else pd.DataFrame(index=ohlcv.index)
    scores = compute_buoy_and_news_scores(buoy, news)
    rows = walk_signals(scores)
    conn.execute("DELETE FROM daily_signals")
    conn.executemany(
        """
        INSERT INTO daily_signals (
            signal_date, run_ts_utc, buoy_phys_z, buoy_staleness_days, news_z, regime,
            hold_bars_remaining, target_w_FRO, target_w_STNG, target_w_USO, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.execute("DELETE FROM executions")
    conn.execute("DELETE FROM daily_nav")
    conn.commit()
    settle_pending_bars(conn, ohlcv)
    export_logs(conn)


def main() -> None:
    parser = argparse.ArgumentParser(description="US Gulf buoy-only paper account. No broker.")
    parser.add_argument("--mode", choices=["run", "status"], default="run")
    args = parser.parse_args()

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        init_db(conn)
        if args.mode == "status":
            export_logs(conn)
            print(STATUS_MD.read_text())
            return
        run_cycle(conn)
        print("Paper trading cycle complete. Status written to", STATUS_MD)


if __name__ == "__main__":
    main()
