"""Offline point-in-time panel builder for CCFA V2.2 and V3."""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

import scripts.paper_trade_us_gulf as paper
from src.ccfa_strategy import CCFAStrategy
from src.ccfa_v2.config import COST_BPS, TICKERS as V2_TICKERS
from src.ccfa_v2.diagnostics import summarize
from src.ccfa_v2.execution import evaluate_strategy
from src.ccfa_v2_1.challengers import CHALLENGER_SPECS, run_challenger

ETFS = (
    "USO", "SPY", "XLE", "XLF", "XLK", "XLV", "XLI", "XLP", "XLY", "XLU", "XLB", "XLRE", "XLC",
)

TANKERS = ("FRO", "STNG", "DHT", "TNK", "INSW", "ASC", "TRMD")

# 121 liquid US equities across all 11 GICS sectors (11 per sector) for V3 cross-sectional sleeves.
SECTOR_EQUITIES: dict[str, tuple[str, ...]] = {
    "Energy": ("XOM", "CVX", "COP", "SLB", "EOG", "MPC", "PSX", "VLO", "OXY", "HAL", "DVN"),
    "Financials": ("JPM", "BAC", "WFC", "GS", "MS", "C", "BLK", "SCHW", "AXP", "USB", "PNC"),
    "Technology": ("AAPL", "MSFT", "NVDA", "AVGO", "ORCL", "CRM", "ADBE", "CSCO", "AMD", "QCOM", "INTC"),
    "Healthcare": ("UNH", "JNJ", "LLY", "ABBV", "MRK", "PFE", "TMO", "ABT", "DHR", "AMGN", "BMY"),
    "Industrials": ("CAT", "DE", "HON", "UNP", "UPS", "BA", "GE", "RTX", "LMT", "ETN", "EMR"),
    "ConsumerStaples": ("PG", "KO", "PEP", "WMT", "COST", "PM", "MO", "CL", "MDLZ", "GIS", "KMB"),
    "ConsumerDiscretionary": ("AMZN", "TSLA", "HD", "MCD", "NKE", "LOW", "SBUX", "TJX", "BKNG", "GM", "F"),
    "Utilities": ("NEE", "DUK", "SO", "D", "AEP", "EXC", "SRE", "XEL", "ED", "PEG", "WEC"),
    "Materials": ("LIN", "APD", "SHW", "FCX", "NEM", "DOW", "DD", "NUE", "VMC", "MLM", "PPG"),
    "RealEstate": ("PLD", "AMT", "EQIX", "PSA", "SPG", "O", "WELL", "DLR", "CCI", "AVB", "EQR"),
    "CommunicationServices": ("GOOGL", "META", "NFLX", "DIS", "CMCSA", "VZ", "T", "TMUS", "CHTR", "EA", "TTWO"),
}

ALL_EQUITIES: tuple[str, ...] = TANKERS + tuple(
    t for tickers in SECTOR_EQUITIES.values() for t in tickers
)

TANKER_BPS = {"FRO": 25.0, "STNG": 25.0, "DHT": 30.0, "TNK": 25.0, "INSW": 25.0, "ASC": 30.0, "TRMD": 30.0}
PANEL_COLUMNS = [
    "date", "ticker", "open", "close", "bps", "borrow_bps",
    "eligible", "kind", "news_z", "buoy_phys_z", "buoy_staleness_days",
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_v1_snapshot_baseline(snap_dir: Path) -> dict[str, float | int]:
    """Reproduce V1 walk_signals and A_production against the frozen V2 snapshot without calling old main()."""
    market = pd.read_csv(snap_dir / "market_ohlcv_gulf.csv", index_col=0, parse_dates=True)
    market.index = pd.to_datetime(market.index).tz_localize(None).normalize()
    market = market[~market.index.duplicated(keep="last")].sort_index()

    panel = pd.read_parquet(snap_dir / "osint_us_gulf_5y.parquet")
    panel.index = pd.to_datetime(panel.index).tz_localize(None).normalize()
    stored = pd.read_csv(snap_dir / "paper_daily_signals.csv", parse_dates=["signal_date"])
    stored["signal_date"] = pd.to_datetime(stored["signal_date"]).dt.normalize()
    stored = stored.drop_duplicates("signal_date").set_index("signal_date")

    opens = market.rename(columns={f"open_{t}": t for t in V2_TICKERS})[list(V2_TICKERS)]
    scores = compute_causal_scores(panel, opens.index)

    walked_rows = paper.walk_signals(scores)
    walked = pd.DataFrame(
        walked_rows,
        columns=["signal_date", "run_ts", "buoy", "stale", "news", "regime", "hold", "FRO", "STNG", "USO", "notes"],
    )
    walked["signal_date"] = pd.to_datetime(walked["signal_date"])
    walked = walked.set_index("signal_date")
    common = walked.index.intersection(stored.index)
    regime_match = float((walked.loc[common, "regime"] == stored.loc[common, "regime"]).mean())
    weight_match = float(
        np.isclose(
            walked.loc[common, list(V2_TICKERS)].to_numpy(dtype=float),
            stored.loc[common, [f"target_w_{t}" for t in V2_TICKERS]].to_numpy(dtype=float),
            atol=1e-8,
        )
        .all(axis=1)
        .mean()
    )

    w_a, _ = run_challenger(scores, CHALLENGER_SPECS[0])
    path_a = evaluate_strategy(w_a, opens, cost_bps=COST_BPS)
    stats_a = summarize(path_a)
    return {
        "common_days": int(len(common)),
        "regime_match": regime_match,
        "weight_match": weight_match,
        "a_prod_entries": int(stats_a["entries"]),
        "a_prod_sharpe_net": float(stats_a["sharpe_net"]),
        "a_prod_max_dd": float(stats_a["max_drawdown"]),
    }


def compute_causal_scores(osint_panel: pd.DataFrame, trading_index: pd.DatetimeIndex) -> pd.DataFrame:
    """Compute exact production buoy_phys_z, buoy_staleness_days, news_z, and news_ok on trading_index."""
    strat = CCFAStrategy(
        exog_panel=osint_panel,
        z_window=60,
        news_fade_thresh=2.0,
        hold_bars=5,
        fusion_mode="buoy_only",
        strict_no_buoy_ffill=True,
        ais_min_periods=10,
    )
    keep = [c for c in osint_panel.columns if c not in ("ais_avg_sog", "ais_dwell_count", "buoy_age_days")]
    exog = osint_panel[keep].reindex(trading_index, method="ffill")
    if "buoy_age_days" in osint_panel.columns:
        exog["buoy_age_days"] = osint_panel["buoy_age_days"].reindex(trading_index)
    weather_z = strat._rolling_z(exog["weather_raw"], 60)
    news_z = strat._rolling_z(exog["article_count"], 60)
    phys_z = strat._compute_phys_z(exog, weather_z)
    buoy = pd.DataFrame({"buoy_phys_z": phys_z}, index=trading_index)
    news = pd.DataFrame({"news_z": news_z}, index=trading_index)
    scores = paper.compute_buoy_and_news_scores(buoy, news)
    scores["news_ok"] = news_z.reindex(scores.index).notna()
    # Keep unknown news strictly null rather than 0.0
    scores.loc[~scores["news_ok"], "news_z"] = np.nan
    return scores


def fetch_or_load_v3_market_cache(
    cache_path: Path,
    tanker_cache_path: Path,
    start_date: str = "2023-08-01",
    end_date: str = "2026-12-17",
    force_refresh: bool = False,
) -> tuple[pd.DataFrame, dict[str, str]]:
    """
    Download or load adjusted Open, Close, Volume, Dividends, Stock Splits for ETFs and equities.
    Reuses existing V2.1 tanker cache for the 8 tanker/USO tickers where available.
    Returns (multiindex-like flat wide DataFrame, status dict per ticker).
    """
    if cache_path.exists() and not force_refresh:
        cached = pd.read_parquet(cache_path)
        statuses = {c.replace("open_", ""): "cached" for c in cached.columns if c.startswith("open_")}
        return cached, statuses

    import yfinance as yf

    parts: list[pd.DataFrame] = []
    statuses: dict[str, str] = {}

    if tanker_cache_path.exists():
        t_raw = pd.read_parquet(tanker_cache_path)
        t_raw.index = pd.to_datetime(t_raw.index).tz_localize(None).normalize()
        parts.append(t_raw)
        for t in ("FRO", "STNG", "DHT", "TNK", "INSW", "ASC", "TRMD", "USO"):
            if f"open_{t}" in t_raw.columns:
                statuses[t] = "reused_v2_1_cache"

    to_fetch = [t for t in list(ETFS) + list(ALL_EQUITIES) if t not in statuses]
    to_fetch = list(dict.fromkeys(to_fetch))

    batch_size = 25
    for i in range(0, len(to_fetch), batch_size):
        batch = to_fetch[i : i + batch_size]
        raw = yf.download(batch, start=start_date, end=end_date, auto_adjust=True, actions=True, progress=False, group_by="ticker")
        for ticker in batch:
            try:
                sub = raw[ticker] if isinstance(raw.columns, pd.MultiIndex) else raw
                if sub is None or sub.empty or "Open" not in sub.columns or "Close" not in sub.columns:
                    statuses[ticker] = "empty_download"
                    continue
                sub = sub.copy()
                sub.index = pd.to_datetime(sub.index).tz_localize(None).normalize()
                sub = sub[~sub.index.duplicated(keep="last")].sort_index()
                df_t = pd.DataFrame(
                    {
                        f"open_{ticker}": pd.to_numeric(sub["Open"], errors="coerce"),
                        f"close_{ticker}": pd.to_numeric(sub["Close"], errors="coerce"),
                        f"volume_{ticker}": pd.to_numeric(sub["Volume"], errors="coerce"),
                        f"div_{ticker}": pd.to_numeric(sub.get("Dividends", 0.0), errors="coerce").fillna(0.0),
                        f"split_{ticker}": pd.to_numeric(sub.get("Stock Splits", 0.0), errors="coerce").fillna(0.0),
                    },
                    index=sub.index,
                )
                parts.append(df_t)
                statuses[ticker] = "downloaded_ok"
            except Exception as exc:
                statuses[ticker] = f"error:{type(exc).__name__}"

    combined = pd.concat(parts, axis=1).sort_index()
    combined = combined.loc[:, ~combined.columns.duplicated(keep="first")]
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    combined.to_parquet(cache_path)
    return combined, statuses


def build_v3_panel(
    snap_dir: Path,
    tanker_cache_path: Path,
    market_cache_path: Path,
    out_panel_csv: Path,
    eval_start: str = "2024-01-02",
) -> dict:
    """
    Construct outputs/ccfa_v3/panel.csv strictly from accessible real data.

    Uses 2023-08-01..2023-12-29 as lagged warmup for causal dollar-volume liquidity checks,
    and writes 2024-01-02..last_common_valid_open as the balanced exchange-session panel.
    """
    osint_panel = pd.read_parquet(snap_dir / "osint_us_gulf_5y.parquet")
    osint_panel.index = pd.to_datetime(osint_panel.index).tz_localize(None).normalize()

    raw_mkt, statuses = fetch_or_load_v3_market_cache(market_cache_path, tanker_cache_path)
    raw_mkt.index = pd.to_datetime(raw_mkt.index).tz_localize(None).normalize()

    # Anchor session calendar to SPY valid positive Open/Close up to 2026-12-14 (matching V2.1 tanker cache)
    spy_valid = (
        raw_mkt["open_SPY"].notna()
        & (raw_mkt["open_SPY"] > 0)
        & raw_mkt["close_SPY"].notna()
        & (raw_mkt["close_SPY"] > 0)
    )
    # Also require FRO/USO valid positive Open/Close (never fabricate prices on trailing incomplete bar)
    fro_valid = raw_mkt["open_FRO"].notna() & (raw_mkt["open_FRO"] > 0) & raw_mkt["close_FRO"].notna() & (raw_mkt["close_FRO"] > 0)
    all_sessions = raw_mkt.index[spy_valid & fro_valid].sort_values().unique()
    eval_sessions = all_sessions[all_sessions >= pd.Timestamp(eval_start)]

    # Keep only tickers with 100% valid positive Open & Close across all eval_sessions (required by starter clean-matrix check)
    # and document any excluded tickers honestly in the manifest / gap report.
    candidate_tickers = list(dict.fromkeys(list(ETFS) + list(ALL_EQUITIES)))
    included_tickers: list[str] = []
    excluded_tickers: dict[str, str] = {}

    for t in candidate_tickers:
        oc, cc = f"open_{t}", f"close_{t}"
        if oc not in raw_mkt.columns or cc not in raw_mkt.columns:
            excluded_tickers[t] = statuses.get(t, "missing_columns")
            continue
        sub_o = raw_mkt.loc[eval_sessions, oc]
        sub_c = raw_mkt.loc[eval_sessions, cc]
        if sub_o.isna().any() or sub_c.isna().any() or (sub_o <= 0).any() or (sub_c <= 0).any():
            n_bad = int((sub_o.isna() | sub_c.isna() | (sub_o <= 0) | (sub_c <= 0)).sum())
            excluded_tickers[t] = f"incomplete_bars({n_bad})"
            continue
        included_tickers.append(t)

    scores = compute_causal_scores(osint_panel, eval_sessions)

    etf_set = set(ETFS)
    tanker_set = set(TANKERS)
    rows: list[pd.DataFrame] = []

    for t in included_tickers:
        kind = "etf" if t in etf_set else "stock"
        op_all = raw_mkt.loc[all_sessions, f"open_{t}"].astype(float)
        cl_all = raw_mkt.loc[all_sessions, f"close_{t}"].astype(float)
        vol_all = raw_mkt.loc[all_sessions, f"volume_{t}"].astype(float)
        adv_lag20 = (cl_all * vol_all).shift(1).rolling(20, min_periods=10).median()

        op = op_all.loc[eval_sessions]
        cl = cl_all.loc[eval_sessions]
        adv = adv_lag20.loc[eval_sessions]

        if kind == "etf":
            bps = np.full(len(eval_sessions), 5.0)
            borrow = np.full(len(eval_sessions), 50.0)
            elig = np.where(adv.notna() & (adv > 0), 1, 0)
        elif t in tanker_set:
            # Causal tiered tanker bps matching V2.1 liquidity tiers; $3M lagged ADV floor.
            bps = np.where(adv >= 20_000_000.0, 25.0, np.where(adv >= 5_000_000.0, 30.0, 40.0))
            borrow = np.full(len(eval_sessions), 200.0)
            elig = np.where(adv.notna() & (adv >= 3_000_000.0), 1, 0)
        else:
            # General US equities: tiered bps by lagged ADV, $20M ADV liquidity floor
            bps = np.where(adv >= 100_000_000.0, 10.0, np.where(adv >= 20_000_000.0, 15.0, 25.0))
            borrow = np.full(len(eval_sessions), 200.0)
            elig = np.where(adv.notna() & (adv >= 20_000_000.0), 1, 0)

        df_t = pd.DataFrame(
            {
                "date": eval_sessions.strftime("%Y-%m-%d"),
                "ticker": t,
                "open": op.to_numpy(dtype=float),
                "close": cl.to_numpy(dtype=float),
                "bps": bps,
                "borrow_bps": borrow,
                "eligible": elig.astype(int),
                "kind": kind,
                "news_z": scores["news_z"].to_numpy(dtype=float) if t == "FRO" else np.nan,
                "buoy_phys_z": scores["buoy_phys_z"].to_numpy(dtype=float) if t == "FRO" else np.nan,
                "buoy_staleness_days": scores["buoy_staleness_days"].to_numpy(dtype=float) if t == "FRO" else np.nan,
            }
        )
        rows.append(df_t)

    panel_out = pd.concat(rows, ignore_index=True)[PANEL_COLUMNS]
    out_panel_csv.parent.mkdir(parents=True, exist_ok=True)
    panel_out.to_csv(out_panel_csv, index=False)

    return {
        "n_sessions": int(len(eval_sessions)),
        "start_date": str(eval_sessions.min().date()),
        "end_date": str(eval_sessions.max().date()),
        "n_etfs": int(sum(1 for t in included_tickers if t in etf_set)),
        "n_tankers": int(sum(1 for t in included_tickers if t in tanker_set)),
        "n_sector_equities": int(sum(1 for t in included_tickers if t not in etf_set and t not in tanker_set)),
        "n_total_tickers": int(len(included_tickers)),
        "included_tickers": included_tickers,
        "excluded_tickers": excluded_tickers,
        "panel_rows": int(len(panel_out)),
    }
