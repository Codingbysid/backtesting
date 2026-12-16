"""
OSINT & Exogenous Data Loader for CCFA
--------------------------------------
Fetches and caches 5-year daily exogenous features ($0 stack):
  1. Open-Meteo ERA5 Archive (wind speed, wind gusts, precipitation)
  2. GDELT 2.0 daily article volume & tone (BigQuery CSV preferred; DOC 2.0 API fallback)
  3. CBOE Crude Oil Volatility Index (^OVX) via yfinance
  4. Optional NOAA MarineCadastre AIS CSV (avg_sog, dwell_count) for full physical friction
"""

from __future__ import annotations

import os
from pathlib import Path
import time
from typing import List, Optional

import numpy as np
import pandas as pd
import requests
import yfinance as yf

REGION_PRESETS = {
    "hormuz": {
        "lat": 25.12,
        "lon": 56.33,  # Fujairah / Strait of Hormuz coastal approach
        "gdelt_query": '(hormuz OR fujairah OR "bandar abbas" OR "persian gulf") (oil OR tanker OR maritime OR shipping)',
        "wiki_articles": ["Strait_of_Hormuz", "Persian_Gulf", "Iran"],
    },
    "us_gulf": {
        "lat": 29.30,
        "lon": -94.75,  # Galveston / Houston Ship Channel approach
        "gdelt_query": '(houston OR galveston OR "sabine pass" OR "gulf of mexico") (oil OR tanker OR refinery OR shipping)',
        "wiki_articles": ["Houston_Ship_Channel", "Port_of_Houston"],
    },
}


def fetch_open_meteo_era5(lat: float, lon: float, start_date: str, end_date: str) -> pd.DataFrame:
    """Fetches daily ERA5 weather from Open-Meteo Archive API (free for research)."""
    url = "https://archive-api.open-meteo.com/v1/archive"
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start_date,
        "end_date": end_date,
        "daily": "wind_speed_10m_max,wind_gusts_10m_max,precipitation_sum",
        "timezone": "UTC",
    }
    resp = requests.get(url, params=params, timeout=30)
    resp.raise_for_status()
    daily = resp.json()["daily"]

    df = pd.DataFrame(daily)
    df["date"] = pd.to_datetime(df["time"])
    df = df.set_index("date").drop(columns=["time"])
    df["weather_raw"] = (
        0.50 * df["wind_speed_10m_max"].fillna(0.0)
        + 0.35 * df["wind_gusts_10m_max"].fillna(0.0)
        + 0.15 * df["precipitation_sum"].fillna(0.0)
    )
    return df[["weather_raw", "wind_speed_10m_max", "wind_gusts_10m_max", "precipitation_sum"]]


def fetch_gdelt_doc_timeline(query: str, start_date: str, end_date: str) -> pd.DataFrame:
    """
    Fallback puller using GDELT DOC 2.0 timelinevolraw in 90-day chunks (1 req / 5s).
    Note: For guaranteed 5-year completeness, export from BigQuery and pass --gdelt-csv.
    """
    url = "https://api.gdeltproject.org/api/v2/doc/doc"
    headers = {"User-Agent": "BacktestingCCFA/1.0"}
    start_ts = pd.Timestamp(start_date)
    end_ts = pd.Timestamp(end_date)

    rows = []
    cur = start_ts
    while cur < end_ts:
        nxt = min(cur + pd.Timedelta(days=90), end_ts)
        params = {
            "query": query,
            "mode": "timelinevolraw",
            "format": "json",
            "startdatetime": cur.strftime("%Y%m%d000000"),
            "enddatetime": nxt.strftime("%Y%m%d235959"),
        }
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=30)
            if resp.status_code == 200 and "json" in resp.headers.get("Content-Type", "").lower():
                timeline = resp.json().get("timeline", [])
                if timeline and "data" in timeline[0]:
                    for pt in timeline[0]["data"]:
                        rows.append(
                            {
                                "date": pd.to_datetime(pt["date"][:8], format="%Y%m%d"),
                                "article_count": float(pt.get("value", 0.0)),
                            }
                        )
        except Exception:
            pass
        cur = nxt + pd.Timedelta(days=1)
        time.sleep(5.2)  # Respect GDELT 1 req / 5s rate limit

    if not rows:
        print("[OSINT] Warning: GDELT DOC 2.0 returned 0 rows; defaulting article_count=0.0.")
        idx = pd.date_range(start_date, end_date, freq="D")
        return pd.DataFrame({"article_count": 0.0}, index=idx)

    df = pd.DataFrame(rows).groupby("date", as_index=True)["article_count"].sum().to_frame()
    nonzero_days = int((df["article_count"] > 0).sum())
    print(f"[OSINT] GDELT DOC 2.0 fetched {len(df)} days ({nonzero_days} non-zero article days).")
    return df.sort_index()


def fetch_wiki_attention(
    articles: list[str], start_date: str, end_date: str
) -> pd.DataFrame:
    """Fetches 5-year daily Wikipedia pageviews as a $0 headline-attention proxy."""
    s = pd.Timestamp(start_date).strftime("%Y%m%d")
    e = pd.Timestamp(end_date).strftime("%Y%m%d")
    headers = {"User-Agent": "BacktestingCCFA/1.0 (research)"}
    frames = []
    for title in articles:
        url = (
            f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
            f"en.wikipedia/all-access/all-agents/{title}/daily/{s}/{e}"
        )
        resp = requests.get(url, headers=headers, timeout=30)
        if resp.status_code == 200:
            items = resp.json().get("items", [])
            if items:
                df = pd.DataFrame(
                    [
                        {
                            "date": pd.to_datetime(x["timestamp"][:8], format="%Y%m%d"),
                            title: float(x["views"]),
                        }
                        for x in items
                    ]
                ).set_index("date")
                frames.append(df)
    if not frames:
        idx = pd.date_range(start_date, end_date, freq="D")
        return pd.DataFrame({"article_count": 0.0}, index=idx)

    combined = pd.concat(frames, axis=1).fillna(0.0).sort_index()
    print(f"[OSINT] Wikimedia Pageviews fetched {len(combined)} days for {articles}.")
    return combined.sum(axis=1).to_frame(name="article_count")


def fetch_ovx(start_date: str, end_date: str) -> pd.DataFrame:
    """Fetches CBOE Crude Oil Volatility Index (^OVX) via yfinance."""
    raw = yf.download("^OVX", start=start_date, end=end_date, auto_adjust=True, progress=False)
    if raw.empty:
        idx = pd.date_range(start_date, end_date, freq="D")
        return pd.DataFrame({"ovx": 35.0}, index=idx)
    close = raw["Close"]
    if isinstance(close, pd.DataFrame):
        close = close.iloc[:, 0]
    df = close.to_frame(name="ovx")
    df.index = pd.to_datetime(df.index).tz_localize(None)
    return df


def _load_daily_table(path: str) -> pd.DataFrame:
    """Loads a daily CSV or Parquet table and normalizes to avg_sog + dwell_count."""
    p = Path(path)
    if p.suffix.lower() in (".parquet", ".pq"):
        df = pd.read_parquet(p)
    else:
        df = pd.read_csv(p)

    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None).dt.normalize()
        df = df.set_index("date")
    elif "obs_date" in df.columns:
        df["date"] = pd.to_datetime(df["obs_date"]).dt.tz_localize(None).dt.normalize()
        df = df.set_index("date")
    elif isinstance(df.index, pd.DatetimeIndex):
        df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    else:
        raise ValueError(f"AIS table {path} must have a 'date' or 'obs_date' column or DatetimeIndex.")

    df = df.sort_index()
    if {"avg_sog", "dwell_count"}.issubset(df.columns):
        out = df[["avg_sog", "dwell_count"]].copy()
    elif {"tanker_count", "slow_dwell_share"}.issubset(df.columns):
        dwell_share = df["slow_dwell_share"].astype(float).clip(0.0, 1.0)
        out = pd.DataFrame(
            {
                "avg_sog": (1.0 - dwell_share) * 15.0,
                "dwell_count": df["tanker_count"].astype(float) * dwell_share,
            },
            index=df.index,
        )
    else:
        raise ValueError(
            f"AIS table {path} missing required columns; found {list(df.columns)}"
        )

    return out.groupby(level=0).mean().sort_index()


def _compute_staleness_days(full_idx: pd.DatetimeIndex, observed_idx: pd.DatetimeIndex) -> pd.Series:
    """Computes calendar days elapsed since the most recent observed buoy reading (causal)."""
    obs_set = set(pd.to_datetime(observed_idx).tz_localize(None).normalize())
    last_obs: Optional[pd.Timestamp] = None
    ages: List[float] = []
    for d in full_idx:
        if d in obs_set:
            last_obs = d
            ages.append(0.0)
        elif last_obs is not None:
            ages.append(float((d - last_obs).days))
        else:
            ages.append(np.nan)
    return pd.Series(ages, index=full_idx, name="buoy_age_days")


def load_osint_panel(
    region: str = "hormuz",
    start_date: str = "2021-12-01",
    end_date: str = "2026-11-30",
    gdelt_csv: Optional[str] = None,
    ais_csv: Optional[str] = None,
    real_ais_path: Optional[str] = None,
    max_buoy_staleness_days: int = 3,
    cache_path: str = "outputs/osint_panel.parquet",
    force_refresh: bool = False,
) -> pd.DataFrame:
    """
    Builds and caches a daily UTC-indexed exogenous DataFrame containing:
      - weather_raw
      - article_count
      - ovx
      - optional: avg_sog, dwell_count, buoy_age_days (NDBC / baseline marine friction, staleness-capped)
      - optional: ais_avg_sog, ais_dwell_count (real MarineCadastre tanker AIS, never forward-filled)
    """
    cache_file = Path(cache_path)
    if cache_file.exists() and not force_refresh:
        cached = pd.read_parquet(cache_file)
        has_buoy_age = "buoy_age_days" in cached.columns
        has_real_ais = real_ais_path is None or {"ais_avg_sog", "ais_dwell_count"}.issubset(cached.columns)
        if has_buoy_age and has_real_ais:
            return cached

    preset = REGION_PRESETS[region]
    print(f"[OSINT] Fetching Open-Meteo ERA5 weather for {region} ({start_date} -> {end_date})...")
    weather = fetch_open_meteo_era5(preset["lat"], preset["lon"], start_date, end_date)

    print("[OSINT] Fetching ^OVX volatility regime series...")
    ovx = fetch_ovx(start_date, end_date)

    if gdelt_csv and os.path.exists(gdelt_csv):
        print(f"[OSINT] Loading GDELT 5-year CSV from {gdelt_csv}...")
        gdelt = pd.read_csv(gdelt_csv, parse_dates=["date"]).set_index("date")
        gdelt = gdelt[["article_count"]].sort_index()
    else:
        print("[OSINT] No GDELT CSV provided; pulling 5-year Wikimedia Pageviews attention proxy...")
        gdelt = fetch_wiki_attention(preset["wiki_articles"], start_date, end_date)

    # Combine on a continuous daily calendar
    full_idx = pd.date_range(start_date, end_date, freq="D")
    panel = pd.DataFrame(index=full_idx)
    panel = panel.join(weather, how="left").join(gdelt, how="left").join(ovx, how="left")

    if ais_csv and os.path.exists(ais_csv):
        print(f"[OSINT] Loading baseline marine/buoy friction table from {ais_csv}...")
        buoy = _load_daily_table(ais_csv)
        cols = [c for c in ("avg_sog", "dwell_count") if c in buoy.columns]
        panel = panel.join(buoy[cols], how="left")
        obs_dates = buoy.dropna(subset=cols, how="all").index if cols else pd.DatetimeIndex([])
        panel["buoy_age_days"] = _compute_staleness_days(full_idx, obs_dates)
    else:
        panel["buoy_age_days"] = np.nan

    # Keep real AIS in separate columns without forward-filling across unobserved days
    if real_ais_path and os.path.exists(real_ais_path):
        print(f"[OSINT] Loading real tanker AIS table from {real_ais_path}...")
        real_ais = _load_daily_table(real_ais_path).rename(
            columns={"avg_sog": "ais_avg_sog", "dwell_count": "ais_dwell_count"}
        )
        panel = panel.join(real_ais[["ais_avg_sog", "ais_dwell_count"]], how="left")
        obs_days = int(panel["ais_avg_sog"].notna().sum())
        print(f"[OSINT] Real AIS coverage on daily panel: {obs_days}/{len(panel)} days.")

    # Forward-fill dense series + buoy metrics (capped at max_buoy_staleness_days)
    no_ffill_cols = {"ais_avg_sog", "ais_dwell_count", "buoy_age_days"}
    ffill_cols = [c for c in panel.columns if c not in no_ffill_cols]
    panel[ffill_cols] = panel[ffill_cols].ffill()

    buoy_cols = [c for c in ("avg_sog", "dwell_count") if c in panel.columns]
    if buoy_cols and "buoy_age_days" in panel.columns:
        stale_mask = panel["buoy_age_days"].isna() | (
            panel["buoy_age_days"] > float(max_buoy_staleness_days)
        )
        panel.loc[stale_mask, buoy_cols] = np.nan

    cache_file.parent.mkdir(parents=True, exist_ok=True)
    panel.to_parquet(cache_file)
    return panel


def fetch_open_meteo_recent(lat: float, lon: float, past_days: int = 14) -> pd.DataFrame:
    """Fetches recent daily weather (including today) via Open-Meteo Forecast API."""
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "wind_speed_10m_max,wind_gusts_10m_max,precipitation_sum",
        "past_days": min(max(int(past_days), 1), 92),
        "forecast_days": 1,
        "timezone": "UTC",
    }
    resp = requests.get(url, params=params, timeout=20)
    resp.raise_for_status()
    daily = resp.json()["daily"]

    df = pd.DataFrame(daily)
    df["date"] = pd.to_datetime(df["time"]).dt.tz_localize(None).dt.normalize()
    df = df.set_index("date").drop(columns=["time"]).sort_index()
    df["weather_raw"] = (
        0.50 * df["wind_speed_10m_max"].fillna(0.0)
        + 0.35 * df["wind_gusts_10m_max"].fillna(0.0)
        + 0.15 * df["precipitation_sum"].fillna(0.0)
    )
    return df[["weather_raw", "wind_speed_10m_max", "wind_gusts_10m_max", "precipitation_sum"]]


def _parse_ndbc_realtime_text(text: str) -> pd.DataFrame:
    """Parses NOAA NDBC stdmet/realtime2 text into daily avg_sog & dwell_count proxies."""
    raw_lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(raw_lines) < 2:
        return pd.DataFrame(columns=["avg_sog", "dwell_count"])

    header = raw_lines[0].lstrip("#").split()
    rows: List[List[str]] = []
    for ln in raw_lines[1:]:
        if ln.startswith("#"):
            continue
        parts = ln.split()
        if len(parts) >= len(header):
            rows.append(parts[: len(header)])
        elif len(parts) >= 5:
            rows.append(parts + [""] * (len(header) - len(parts)))

    if not rows:
        return pd.DataFrame(columns=["avg_sog", "dwell_count"])

    df = pd.DataFrame(rows, columns=header)
    yr_col = "YYYY" if "YYYY" in df.columns else ("YY" if "YY" in df.columns else None)
    if not yr_col or not {"MM", "DD"}.issubset(df.columns):
        return pd.DataFrame(columns=["avg_sog", "dwell_count"])

    if yr_col == "YY":
        df["YYYY"] = df["YY"].apply(
            lambda x: f"20{str(x).strip()}" if len(str(x).strip()) == 2 else str(x).strip()
        )

    df["date"] = pd.to_datetime(
        df["YYYY"].astype(str).str.strip()
        + "-"
        + df["MM"].astype(str).str.strip().str.zfill(2)
        + "-"
        + df["DD"].astype(str).str.strip().str.zfill(2),
        errors="coerce",
    )
    df = df.dropna(subset=["date"])
    df["date"] = df["date"].dt.tz_localize(None).dt.normalize()

    for col in ("WSPD", "GST", "WVHT"):
        if col in df.columns:
            s = pd.to_numeric(df[col], errors="coerce")
            df[col] = s.where(s < 90.0, np.nan)
        else:
            df[col] = np.nan

    valid_obs = df[["WSPD", "GST", "WVHT"]].notna().any(axis=1)
    df = df.loc[valid_obs].copy()
    if df.empty:
        return pd.DataFrame(columns=["avg_sog", "dwell_count"])

    wspd_kt = df["WSPD"].fillna(0.0) * 1.94384
    gst_kt = df["GST"].fillna(df["WSPD"]).fillna(0.0) * 1.94384
    wvht_m = df["WVHT"].fillna(0.0)

    df["sog_proxy"] = (25.0 - 0.35 * wspd_kt - 0.15 * gst_kt).clip(lower=2.0)
    df["dwell_proxy"] = wvht_m * 10.0 + (gst_kt > 25.0).astype(float) * 5.0

    return pd.DataFrame(
        {
            "avg_sog": df.groupby("date")["sog_proxy"].mean(),
            "dwell_count": df.groupby("date")["dwell_proxy"].max(),
        }
    ).sort_index()


def fetch_ndbc_realtime(station: str = "42035") -> pd.DataFrame:
    """Fetches the rolling 45-day NDBC realtime2 buoy feed."""
    url = f"https://www.ndbc.noaa.gov/data/realtime2/{station}.txt"
    resp = requests.get(url, timeout=20)
    resp.raise_for_status()
    return _parse_ndbc_realtime_text(resp.text)


def refresh_osint_panel_tail(
    panel: pd.DataFrame,
    region: str = "us_gulf",
    end_date: Optional[str] = None,
    max_buoy_staleness_days: int = 3,
    ndbc_station: str = "42035",
    cache_path: Optional[str] = "outputs/osint_us_gulf_5y.parquet",
) -> pd.DataFrame:
    """
    Incrementally refreshes missing recent days in an existing OSINT panel from live feeds:
      1. Open-Meteo Forecast (plus ERA5 archive if gap > 14 days)
      2. Wikimedia Pageviews attention
      3. ^OVX via yfinance
      4. NOAA NDBC realtime2 buoy feed (avg_sog, dwell_count, causal buoy_age_days)
    Preserves un-forward-filled `ais_avg_sog` / `ais_dwell_count` and writes atomically.
    """
    work = panel.copy()
    work.index = pd.to_datetime(work.index).tz_localize(None).normalize()
    work = work[~work.index.duplicated(keep="last")].sort_index()

    target_end = (
        pd.Timestamp(end_date).tz_localize(None).normalize()
        if end_date
        else pd.Timestamp.utcnow().tz_localize(None).normalize()
    )
    cached_max = work.index.max()
    if pd.notna(cached_max) and cached_max >= target_end:
        return work

    preset = REGION_PRESETS[region]
    tail_start = (
        (cached_max - pd.Timedelta(days=7))
        if pd.notna(cached_max)
        else (target_end - pd.Timedelta(days=30))
    )
    gap_days = int((target_end - cached_max).days) if pd.notna(cached_max) else 30
    tail_start_str = tail_start.strftime("%Y-%m-%d")
    target_end_str = target_end.strftime("%Y-%m-%d")

    print(
        f"[OSINT Live] Extending {region} panel tail ({cached_max.date() if pd.notna(cached_max) else 'empty'} -> {target_end_str})..."
    )

    if "buoy_age_days" in work.columns:
        hist_buoy_obs = work.index[work["buoy_age_days"] == 0.0]
    elif {"avg_sog", "dwell_count"}.issubset(work.columns):
        hist_buoy_obs = work.dropna(subset=["avg_sog", "dwell_count"], how="all").index
    else:
        hist_buoy_obs = pd.DatetimeIndex([])

    # Restore non-ffilled sparse columns cleanly across extended calendar
    start_cal = work.index.min() if pd.notna(work.index.min()) else tail_start
    full_idx = pd.date_range(start_cal, target_end, freq="D")
    extended = work.reindex(full_idx)

    # 1. Weather (ERA5 for multi-week gaps, forecast API for recent + today)
    weather_parts: List[pd.DataFrame] = []
    if gap_days > 14:
        try:
            weather_parts.append(
                fetch_open_meteo_era5(preset["lat"], preset["lon"], tail_start_str, target_end_str)
            )
        except Exception as exc:
            print(f"[OSINT Live] Open-Meteo ERA5 warning ({type(exc).__name__}: {exc})")
    try:
        weather_parts.append(
            fetch_open_meteo_recent(
                preset["lat"], preset["lon"], past_days=min(92, max(14, gap_days + 7))
            )
        )
    except Exception as exc:
        print(f"[OSINT Live] Open-Meteo forecast warning ({type(exc).__name__}: {exc})")

    for wdf in weather_parts:
        if wdf is not None and not wdf.empty:
            wsub = wdf.loc[(wdf.index >= tail_start) & (wdf.index <= target_end)]
            for col in wsub.columns:
                if col in extended.columns:
                    valid = wsub[col].dropna()
                    extended.loc[valid.index, col] = valid

    # 2. ^OVX
    try:
        ovx_tail = fetch_ovx(tail_start_str, (target_end + pd.Timedelta(days=1)).strftime("%Y-%m-%d"))
        if ovx_tail is not None and not ovx_tail.empty:
            ovx_tail.index = pd.to_datetime(ovx_tail.index).tz_localize(None).normalize()
            ovx_sub = ovx_tail.loc[(ovx_tail.index >= tail_start) & (ovx_tail.index <= target_end)]
            if "ovx" in extended.columns and "ovx" in ovx_sub.columns:
                valid = ovx_sub["ovx"].dropna()
                extended.loc[valid.index, "ovx"] = valid
    except Exception as exc:
        print(f"[OSINT Live] ^OVX warning ({type(exc).__name__}: {exc})")

    # 3. Wikimedia Pageviews attention
    try:
        wiki_tail = fetch_wiki_attention(preset["wiki_articles"], tail_start_str, target_end_str)
        if wiki_tail is not None and not wiki_tail.empty:
            wiki_tail.index = pd.to_datetime(wiki_tail.index).tz_localize(None).normalize()
            w_sub = wiki_tail.loc[(wiki_tail.index >= tail_start) & (wiki_tail.index <= target_end)]
            if "article_count" in extended.columns and "article_count" in w_sub.columns:
                valid = w_sub["article_count"].dropna()
                extended.loc[valid.index, "article_count"] = valid
    except Exception as exc:
        print(f"[OSINT Live] Wikimedia warning ({type(exc).__name__}: {exc})")

    # 4. NDBC realtime2 buoy telemetry
    new_buoy_obs = pd.DatetimeIndex([])
    try:
        ndbc_df = fetch_ndbc_realtime(ndbc_station)
        if ndbc_df is not None and not ndbc_df.empty:
            ndbc_sub = ndbc_df.loc[(ndbc_df.index >= tail_start) & (ndbc_df.index <= target_end)]
            if not ndbc_sub.empty:
                new_buoy_obs = ndbc_sub.index
                for col in ("avg_sog", "dwell_count"):
                    if col in extended.columns and col in ndbc_sub.columns:
                        valid = ndbc_sub[col].dropna()
                        extended.loc[valid.index, col] = valid
                print(
                    f"[OSINT Live] NDBC {ndbc_station}: {len(ndbc_sub)} daily obs ({ndbc_sub.index.min().date()} -> {ndbc_sub.index.max().date()})."
                )
    except Exception as exc:
        print(f"[OSINT Live] NDBC {ndbc_station} warning ({type(exc).__name__}: {exc})")

    all_buoy_obs = hist_buoy_obs.union(new_buoy_obs)
    extended["buoy_age_days"] = _compute_staleness_days(full_idx, all_buoy_obs)

    # Clear cached buoy rows beyond old cached_max prior to causal ffill so stale values aren't carried unboundedly
    no_ffill_cols = {"ais_avg_sog", "ais_dwell_count", "buoy_age_days"}
    ffill_cols = [c for c in extended.columns if c not in no_ffill_cols]
    extended[ffill_cols] = extended[ffill_cols].ffill()

    buoy_cols = [c for c in ("avg_sog", "dwell_count") if c in extended.columns]
    if buoy_cols:
        stale_mask = extended["buoy_age_days"].isna() | (
            extended["buoy_age_days"] > float(max_buoy_staleness_days)
        )
        extended.loc[stale_mask, buoy_cols] = np.nan

    if cache_path:
        cache_file = Path(cache_path)
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_file = cache_file.with_suffix(".tmp.parquet")
        extended.to_parquet(tmp_file)
        tmp_file.replace(cache_file)

    return extended
