"""Point-in-time data adapter. Research caches stay read-only."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from src.event_alpha.config import ALL_DOWNLOAD_TICKERS, EQUITY_UNIVERSE, SECTOR_ETFS
from src.event_alpha.data_loader import fetch_or_load_event_ohlcv
from src.event_alpha.config import EventAlphaConfig
from src.event_alpha_v5.data import fetch_or_load_v5_ohlcv
from src.event_alpha_v7.benchmark import load_inputs
from src.event_alpha_v71.data import load_full_etf_history, verify_cache_hashes
from src.event_alpha_v72.cash import load_known_rates
from src.event_alpha_v8.etf import ORIGINAL_ETFS
from src.event_alpha_final.config import LIVE_DIR, OUT_DIR
from src.event_alpha_final.execution import xnys_calendar

CFG = EventAlphaConfig()
PRICE_DIR = LIVE_DIR / "prices"
RATE_DIR = LIVE_DIR / "rates"
SNAP_DIR = LIVE_DIR / "snapshots"
MANIFEST_DIR = LIVE_DIR / "manifests"


def ensure_live_dirs():
    for path in (PRICE_DIR, RATE_DIR, SNAP_DIR, MANIFEST_DIR, LIVE_DIR / "filings"):
        path.mkdir(parents=True, exist_ok=True)


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def write_snapshot(kind: str, session: str, payload: dict) -> Path:
    ensure_live_dirs()
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    digest = sha256_bytes(encoded)
    path = SNAP_DIR / f"{kind}_{session}_{digest[:12]}.json"
    if not path.exists():
        path.write_bytes(encoded)
    return path


def load_research_bundle():
    verify_cache_hashes()
    return load_inputs()


def research_calendar():
    bundle = load_research_bundle()
    return bundle["panels"]["open"].index


def _download_yahoo(tickers, start, end):
    import yfinance as yf

    raw = yf.download(
        list(tickers),
        start=str(pd.Timestamp(start).date()),
        end=str((pd.Timestamp(end) + pd.Timedelta(days=1)).date()),
        auto_adjust=True,
        progress=False,
        group_by="ticker",
        threads=True,
    )
    parts = []
    missing = []
    for ticker in tickers:
        try:
            sub = raw[ticker] if isinstance(raw.columns, pd.MultiIndex) else raw
            if sub is None or sub.empty or not {"Open", "High", "Low", "Close", "Volume"}.issubset(sub.columns):
                missing.append(ticker)
                continue
            sub = sub.copy()
            sub.index = pd.to_datetime(sub.index).tz_localize(None).normalize()
            sub = sub[~sub.index.duplicated(keep="last")].sort_index()
            parts.append(
                pd.DataFrame(
                    {
                        f"open_{ticker}": pd.to_numeric(sub["Open"], errors="coerce"),
                        f"high_{ticker}": pd.to_numeric(sub["High"], errors="coerce"),
                        f"low_{ticker}": pd.to_numeric(sub["Low"], errors="coerce"),
                        f"close_{ticker}": pd.to_numeric(sub["Close"], errors="coerce"),
                        f"volume_{ticker}": pd.to_numeric(sub["Volume"], errors="coerce"),
                    },
                    index=sub.index,
                )
            )
        except Exception:
            missing.append(ticker)
    wide = pd.concat(parts, axis=1).sort_index() if parts else pd.DataFrame()
    return wide, missing


def update_prices(asof=None):
    ensure_live_dirs()
    asof = pd.Timestamp(asof or pd.Timestamp.utcnow().tz_localize(None)).normalize()
    research = pd.read_parquet("outputs/event_alpha/ohlcv_2016_2026.parquet")
    research.index = pd.to_datetime(research.index).tz_localize(None).normalize()
    last = pd.Timestamp(research.index.max())
    start = last + pd.Timedelta(days=1)
    live_path = PRICE_DIR / "ohlcv_live.parquet"
    existing = pd.read_parquet(live_path) if live_path.exists() else pd.DataFrame()
    if not existing.empty:
        existing.index = pd.to_datetime(existing.index).tz_localize(None).normalize()
        start = min(start, pd.Timestamp(existing.index.max()) + pd.Timedelta(days=1))
    status = {
        "source": "yahoo_research_continuity",
        "retrieved_utc": datetime.now(timezone.utc).isoformat(),
        "research_last": str(last.date()),
        "requested_through": str(asof.date()),
        "status": "OK",
        "missing": [],
        "revisions": [],
    }
    if start > asof:
        status["status"] = "CURRENT"
        return status
    tickers = list(dict.fromkeys(list(ALL_DOWNLOAD_TICKERS) + list(ORIGINAL_ETFS)))
    wide, missing = _download_yahoo(tickers, start, asof)
    required = list(dict.fromkeys(list(ALL_DOWNLOAD_TICKERS) + list(ORIGINAL_ETFS)))
    absent = [ticker for ticker in required if f"open_{ticker}" not in wide.columns or wide[f"open_{ticker}"].isna().all()]
    status["missing"] = sorted(set(missing + absent))
    if wide.empty:
        status["status"] = "DATA_BLOCKED"
        return status
    if not existing.empty:
        overlap = existing.index.intersection(wide.index)
        for dt in overlap:
            for col in wide.columns:
                if col in existing.columns and pd.notna(existing.at[dt, col]) and pd.notna(wide.at[dt, col]):
                    if abs(float(existing.at[dt, col]) - float(wide.at[dt, col])) > 1e-8:
                        status["revisions"].append({"session": str(pd.Timestamp(dt).date()), "field": col})
        combined = pd.concat([existing, wide.loc[~wide.index.isin(existing.index)]]).sort_index()
    else:
        combined = wide
    tmp = live_path.with_suffix(".tmp.parquet")
    combined.to_parquet(tmp)
    tmp.replace(live_path)
    if status["missing"]:
        status["status"] = "PARTIAL_DATA"
    write_snapshot("prices", str(asof.date()), status)
    (MANIFEST_DIR / "prices.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
    return status


def update_treasury_rates(asof=None):
    import requests

    ensure_live_dirs()
    asof = pd.Timestamp(asof or pd.Timestamp.utcnow().tz_localize(None)).normalize()
    year = int(asof.year)
    url = (
        "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
        f"daily-treasury-rates.csv/{year}/all?type=daily_treasury_bill_rates"
        f"&field_tdr_date_value={year}&page&_format=csv"
    )
    status = {
        "source": "treasury_coupon_equivalent",
        "url": url,
        "retrieved_utc": datetime.now(timezone.utc).isoformat(),
        "status": "OK",
    }
    try:
        resp = requests.get(url, timeout=25)
        resp.raise_for_status()
        path = RATE_DIR / f"tbill_{year}.csv"
        path.write_bytes(resp.content)
        frame = pd.read_csv(path)
        if "13 WEEKS COUPON EQUIVALENT" not in frame.columns:
            raise ValueError("Unexpected Treasury columns")
        frame["Date"] = pd.to_datetime(frame["Date"])
        status["latest_rate_date"] = str(frame["Date"].max().date())
        status["rows"] = int(len(frame))
    except Exception as exc:
        status["status"] = "DATA_BLOCKED"
        status["error"] = str(exc)
    write_snapshot("rates", str(asof.date()), status)
    (MANIFEST_DIR / "rates.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
    return status


def combined_equity_panel():
    panels, _ = fetch_or_load_event_ohlcv(CFG)
    live_path = PRICE_DIR / "ohlcv_live.parquet"
    if not live_path.exists():
        return panels
    live = pd.read_parquet(live_path)
    live.index = pd.to_datetime(live.index).tz_localize(None).normalize()
    research = pd.read_parquet("outputs/event_alpha/ohlcv_2016_2026.parquet")
    research.index = pd.to_datetime(research.index).tz_localize(None).normalize()
    extra = live.loc[~live.index.isin(research.index)]
    if extra.empty:
        return panels
    wide = pd.concat([research, extra], axis=0).sort_index()
    wide = wide[~wide.index.duplicated(keep="first")]
    spy_ok = wide["open_SPY"].gt(0) & wide["close_SPY"].gt(0)
    calendar = wide.index[spy_ok].sort_values().unique()
    available = [t for t in ALL_DOWNLOAD_TICKERS if f"open_{t}" in wide.columns]
    rebuilt = {}
    for field in ("open", "high", "low", "close", "volume"):
        rebuilt[field] = pd.DataFrame(
            {t: wide.reindex(calendar)[f"{field}_{t}"].to_numpy(dtype=float) for t in available},
            index=calendar,
        )
    eq_cols = [t for t in EQUITY_UNIVERSE if t in rebuilt["close"].columns]
    c_eq = rebuilt["close"][eq_cols]
    v_eq = rebuilt["volume"][eq_cols]
    o_eq = rebuilt["open"][eq_cols]
    lag_adv20 = (c_eq * v_eq).shift(1).rolling(20, min_periods=10).median()
    lag_px = c_eq.shift(1)
    rebuilt["eligible"] = (
        c_eq.gt(0.0)
        & o_eq.gt(0.0)
        & lag_px.ge(CFG.min_lagged_price)
        & lag_adv20.ge(CFG.min_lagged_adv_usd)
    ).fillna(False)
    rebuilt["lag_adv20"] = lag_adv20
    return rebuilt


def combined_etf_history():
    opens, closes = load_full_etf_history()
    live_path = PRICE_DIR / "ohlcv_live.parquet"
    if not live_path.exists():
        return opens, closes
    live = pd.read_parquet(live_path)
    live.index = pd.to_datetime(live.index).tz_localize(None).normalize()
    extra = live.loc[~live.index.isin(opens.index)]
    if extra.empty:
        return opens, closes
    tickers = list(ORIGINAL_ETFS) + ["SPY"]
    add_open = pd.DataFrame({t: extra[f"open_{t}"] for t in tickers if f"open_{t}" in extra.columns})
    add_close = pd.DataFrame({t: extra[f"close_{t}"] for t in tickers if f"close_{t}" in extra.columns})
    opens = pd.concat([opens, add_open]).sort_index()
    closes = pd.concat([closes, add_close]).sort_index()
    opens = opens[~opens.index.duplicated(keep="first")]
    closes = closes[~closes.index.duplicated(keep="first")]
    return opens.astype(float), closes.astype(float)


def latest_known_rate(session):
    session = pd.Timestamp(session).normalize()
    frames = []
    from src.event_alpha_v71.cash import load_treasury_coupon_rates

    frames.append(load_treasury_coupon_rates())
    live_files = sorted(RATE_DIR.glob("tbill_*.csv")) if RATE_DIR.exists() else []
    for path in live_files:
        frame = pd.read_csv(path)
        if "13 WEEKS COUPON EQUIVALENT" not in frame.columns:
            continue
        frame["Date"] = pd.to_datetime(frame["Date"])
        frame["rate"] = pd.to_numeric(frame["13 WEEKS COUPON EQUIVALENT"], errors="coerce") / 100.0
        frames.append(frame.dropna(subset=["rate"]).drop_duplicates("Date").set_index("Date")["rate"])
    rates = pd.concat(frames).sort_index()
    rates = rates[~rates.index.duplicated(keep="last")]
    prior = rates.loc[rates.index < session]
    if prior.empty:
        raise ValueError("No point-in-time Treasury rate")
    return float(prior.iloc[-1]), str(pd.Timestamp(prior.index[-1]).date())


def data_freshness():
    ensure_live_dirs()
    research = pd.read_parquet("outputs/event_alpha/ohlcv_2016_2026.parquet")
    research.index = pd.to_datetime(research.index).tz_localize(None).normalize()
    live_path = PRICE_DIR / "ohlcv_live.parquet"
    last_price = pd.Timestamp(research.index.max())
    if live_path.exists():
        live = pd.read_parquet(live_path)
        live.index = pd.to_datetime(live.index).tz_localize(None).normalize()
        if len(live):
            last_price = max(last_price, pd.Timestamp(live.index.max()))
    rates = json.loads((MANIFEST_DIR / "rates.json").read_text()) if (MANIFEST_DIR / "rates.json").exists() else {}
    filings = json.loads((MANIFEST_DIR / "filings.json").read_text()) if (MANIFEST_DIR / "filings.json").exists() else {}
    return {
        "last_price_session": str(last_price.date()),
        "latest_treasury_rate_date": rates.get("latest_rate_date"),
        "last_sec_update": filings.get("retrieved_utc"),
        "price_status": json.loads((MANIFEST_DIR / "prices.json").read_text()).get("status") if (MANIFEST_DIR / "prices.json").exists() else "RESEARCH_CACHE",
        "rate_status": rates.get("status", "RESEARCH_CACHE"),
        "sec_status": filings.get("status", "RESEARCH_CACHE"),
    }
