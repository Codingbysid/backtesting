"""Load the V6 caches and rebuild V6_F, with an optional timestamp correction."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from event_v6.run import CFG, v
from src.event_alpha_v7.timestamps import assign_exchange_signal_dates

ROOT = Path(__file__).resolve().parents[2]
ETF_CACHE = ROOT / "outputs" / "event_v7" / "etf_ohlcv.parquet"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_inputs():
    files = [
        v.V4_CACHE / "ohlcv_2016_2026.parquet",
        v.V4_CACHE / "sec_form4_purchases_2016_2026.parquet",
        v.OUT_DIR / "universe_sp500.csv",
        v.OUT_DIR / "ohlcv_sp500_2016_2026.parquet",
        v.OUT_DIR / "sec_form4_purchases.parquet",
        v.OUT_DIR / "earnings_8k.parquet",
    ]
    missing = [str(p) for p in files if not p.is_file()]
    if missing:
        raise FileNotFoundError("Missing offline inputs: " + ", ".join(missing))
    panels, _ = v.fetch_or_load_event_ohlcv(CFG, cache_path=files[0])
    members, _ = v.load_or_build_universe(files[2])
    wide, _ = v.fetch_or_load_v5_ohlcv(members.ticker.astype(str).tolist(), CFG, cache_path=files[3])
    missing_sessions = panels["open"].index.difference(wide["open"].index)
    if len(missing_sessions):
        raise ValueError("Wider calendar is missing 121-name sessions")
    earn_v6 = v.load_earnings_8k(wide["open"].index, files[5])
    form4 = pd.read_parquet(files[4])
    form4 = form4[form4.ticker.isin(panels["eligible"].columns)].copy()
    earn_raw = pd.read_parquet(files[5])
    return {
        "panels": panels,
        "form4": form4,
        "earn_v6": earn_v6,
        "earn_raw": earn_raw,
        "wide_calendar": wide["open"].index,
        "files": files,
    }


def f_filter(panels, s2):
    r = panels["close"].pct_change(fill_method=None)
    vol = r.shift(1).rolling(20).std()
    kept = []
    for event in s2:
        etf = v.SECTOR_TO_ETF[event.sector]
        excess = r.at[event.signal_date, event.ticker] - r.at[event.signal_date, etf]
        sigma = vol.at[event.signal_date, event.ticker]
        if pd.notna(sigma) and sigma > 0 and excess >= 1.5 * sigma:
            kept.append(event)
    return kept


def build_v6_f(bundle, corrected: bool = False):
    panels = bundle["panels"]
    names = panels["eligible"].columns
    if corrected:
        # Earnings timestamps in V5_A were mapped on the wider calendar.
        earn = assign_exchange_signal_dates(bundle["earn_raw"], bundle["wide_calendar"])
        form4 = assign_exchange_signal_dates(bundle["form4"], bundle["wide_calendar"])
    else:
        earn = bundle["earn_v6"]
        form4 = bundle["form4"]
    earn = earn[earn.ticker.isin(names)]
    s1 = v.generate_s1_v5(form4, panels["eligible"], v.TICKER_TO_SECTOR, hold_bars=60)
    s4 = v.generate_s4_v5(panels, v.TICKER_TO_SECTOR, hold_bars=20)
    s2 = v.generate_s2_earnings_events(panels, earn, v.TICKER_TO_SECTOR, hold_bars=20)
    scaled = f_filter(panels, s2)
    events = v._sort_events(s1 + s4 + scaled)
    return {"s1": s1, "s2": s2, "s2_f": scaled, "s4": s4, "events": events, "earn": earn, "form4": form4}


def load_etf_panel(calendar: pd.DatetimeIndex) -> dict[str, pd.DataFrame]:
    if not ETF_CACHE.is_file():
        raise FileNotFoundError(f"Missing isolated ETF cache: {ETF_CACHE}")
    wide = pd.read_parquet(ETF_CACHE)
    wide.index = pd.to_datetime(wide.index).tz_localize(None).normalize()
    tickers = ["TLT", "IEF", "GLD", "DBC", "UUP", "SPY"]
    opens = pd.DataFrame({t: wide[f"open_{t}"] for t in tickers}).reindex(calendar)
    closes = pd.DataFrame({t: wide[f"close_{t}"] for t in tickers}).reindex(calendar)
    if opens.isna().any().any() or closes.isna().any().any():
        raise ValueError("ETF cache does not cover the equity evaluation calendar")
    return {"open": opens.astype(float), "close": closes.astype(float)}
