"""Current S&P 500 membership plus the original 121-name research universe."""

from __future__ import annotations

from io import StringIO
from pathlib import Path
from typing import Any

import pandas as pd
import requests

from src.event_alpha.config import EQUITY_UNIVERSE, TICKER_TO_SECTOR

GICS_TO_SECTOR: dict[str, str] = {
    "Information Technology": "Technology",
    "Health Care": "Healthcare",
    "Financials": "Financials",
    "Consumer Discretionary": "ConsumerDiscretionary",
    "Communication Services": "CommunicationServices",
    "Industrials": "Industrials",
    "Consumer Staples": "ConsumerStaples",
    "Energy": "Energy",
    "Utilities": "Utilities",
    "Real Estate": "RealEstate",
    "Materials": "Materials",
}

WIKI_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"


def yahoo_ticker(symbol: str) -> str:
    return str(symbol).strip().upper().replace(".", "-")


def load_or_build_universe(
    cache_path: Path = Path("outputs/event_alpha_v5/universe_sp500.csv"),
    force_refresh: bool = False,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_path.exists() and not force_refresh:
        df = pd.read_csv(cache_path)
        df["date_added"] = pd.to_datetime(df["date_added"], errors="coerce")
        return df, {"cached": True, "n": int(len(df))}

    resp = requests.get(WIKI_URL, headers={"User-Agent": "Mozilla/5.0 EventAlphaResearch"}, timeout=30)
    resp.raise_for_status()
    table = pd.read_html(StringIO(resp.text))[0]
    colmap = {str(c).lower().replace(" ", "_"): c for c in table.columns}
    sym_col = colmap.get("symbol", "Symbol")
    gics_col = colmap.get("gics_sector", "GICS Sector")
    added_col = colmap.get("date_added", "Date added")
    cik_col = colmap.get("cik", "CIK")

    clean_rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for _, rec in table.iterrows():
        ticker = yahoo_ticker(rec[sym_col])
        sector = GICS_TO_SECTOR.get(str(rec[gics_col]).strip())
        if not ticker or sector is None:
            continue
        added = pd.to_datetime(rec[added_col], errors="coerce")
        cik = pd.to_numeric(rec[cik_col], errors="coerce")
        clean_rows.append(
            {
                "ticker": ticker,
                "sector": sector,
                "date_added": added,
                "cik": int(cik) if pd.notna(cik) else pd.NA,
                "source": "sp500_wikipedia",
            }
        )
        seen.add(ticker)

    for ticker in EQUITY_UNIVERSE:
        if ticker in seen:
            continue
        clean_rows.append(
            {
                "ticker": ticker,
                "sector": TICKER_TO_SECTOR[ticker],
                "date_added": pd.NaT,
                "cik": pd.NA,
                "source": "original_121",
            }
        )
        seen.add(ticker)

    df = pd.DataFrame(clean_rows).drop_duplicates(subset=["ticker"]).sort_values("ticker").reset_index(drop=True)
    out = df.copy()
    out["date_added"] = pd.to_datetime(out["date_added"], errors="coerce").dt.strftime("%Y-%m-%d")
    out.to_csv(cache_path, index=False)
    df["date_added"] = pd.to_datetime(df["date_added"], errors="coerce")
    meta = {
        "cached": False,
        "n": int(len(df)),
        "n_sp500": int((df["source"] == "sp500_wikipedia").sum()),
        "n_original_only": int((df["source"] == "original_121").sum()),
        "n_with_date_added": int(df["date_added"].notna().sum()),
    }
    return df, meta


def ticker_sector_map(universe: pd.DataFrame) -> dict[str, str]:
    return {str(r.ticker): str(r.sector) for r in universe.itertuples(index=False)}
