"""Versioned security master with stable issuer IDs and honest missing-delisting handling."""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from src.event_alpha.config import EQUITY_UNIVERSE, TICKER_TO_SECTOR
from src.event_alpha_v10.config import ROOT

# Verified public SEC EDGAR CIKs for U0 names absent from universe_sp500.csv (still flagged low OHLCV coverage).
PUBLIC_CIK_SUPPLEMENTS: dict[str, int] = {
    "AVB": 915912,   # AvalonBay Communities, Inc.
    "EQR": 906107,   # Equity Residential
    "EA": 712515,    # Electronic Arts Inc.
}

SECURITY_MASTER_COLUMNS: tuple[str, ...] = (
    "security_id",
    "issuer_id",
    "cik",
    "ticker",
    "ticker_valid_from",
    "ticker_valid_to",
    "exchange",
    "industry",
    "sector",
    "membership_effective_from",
    "membership_effective_to",
    "membership_known_at",
    "delisting_date",
    "delisting_reason",
    "delisting_proceeds",
    "source",
    "source_version",
    "source_known_at",
    "data_quality",
)


def _norm_ticker(val: object) -> str:
    return str(val).strip().upper().replace(".", "-")


def _parse_reason_delisting(reason: str) -> str:
    low = str(reason or "").lower()
    if "bankrupt" in low or "chapter 11" in low or "insolv" in low:
        return "bankruptcy"
    if "acquir" in low or "merger" in low or "merged" in low or "bought" in low or "purchased" in low or "spin" in low:
        return "ma_or_corporate_action"
    if "market cap" in low or "below" in low or "size" in low:
        return "index_rebalance_removal"
    return "unspecified_removal"


def build_security_master(
    universe_sp500_path: Path | None = None,
    sec_company_tickers_path: Path | None = None,
    wiki_changes_path: Path | None = None,
    ohlcv_u0_path: Path | None = None,
    out_path: Path | None = None,
) -> pd.DataFrame:
    """Build versioned security master covering U0 (121 names) plus documented removed S&P 500 names."""
    u500_p = universe_sp500_path or (ROOT / "outputs" / "event_alpha_v5" / "universe_sp500.csv")
    ct_p = sec_company_tickers_path or (ROOT / "outputs" / "event_alpha" / "sec_company_tickers.json")
    chg_p = wiki_changes_path or (ROOT / "outputs" / "event_v8" / "data" / "wikipedia_sp500_changes.csv")
    ohlcv_p = ohlcv_u0_path or (ROOT / "outputs" / "event_alpha" / "ohlcv_2016_2026.parquet")

    u500 = pd.read_csv(u500_p) if u500_p.is_file() else pd.DataFrame(columns=["ticker", "sector", "date_added", "cik", "source"])
    u500["ticker_norm"] = u500["ticker"].map(_norm_ticker)
    u500_by_tk = {row.ticker_norm: row for row in u500.itertuples(index=False)}

    ct_map: dict[str, int] = {}
    if ct_p.is_file():
        raw_ct = json.loads(ct_p.read_text(encoding="utf-8"))
        for entry in raw_ct.values():
            tk = _norm_ticker(entry.get("ticker", ""))
            if tk and entry.get("cik_str") is not None:
                ct_map[tk] = int(entry["cik_str"])

    # Determine OHLCV coverage for U0 tickers
    ohlcv_cov: dict[str, float] = {}
    if ohlcv_p.is_file():
        raw_px = pd.read_parquet(ohlcv_p)
        for tk in EQUITY_UNIVERSE:
            col = f"close_{tk}" if f"close_{tk}" in raw_px.columns else None
            if col is None and isinstance(raw_px.columns, pd.MultiIndex):
                if ("Close", tk) in raw_px.columns:
                    ser = raw_px[("Close", tk)]
                    ohlcv_cov[tk] = float(ser.notna().mean())
                    continue
            if col is not None:
                ohlcv_cov[tk] = float(raw_px[col].notna().mean())
            else:
                ohlcv_cov[tk] = np.nan

    snapshot_known_at = pd.Timestamp("2026-12-21T00:00:00Z")
    rows: list[dict] = []
    u0_set = set(EQUITY_UNIVERSE)

    # 1. All 121 U0 survivor equities
    for tk in EQUITY_UNIVERSE:
        u_row = u500_by_tk.get(tk)
        cik_val = None
        if u_row is not None and pd.notna(getattr(u_row, "cik", np.nan)):
            cik_val = int(u_row.cik)
        elif tk in ct_map:
            cik_val = int(ct_map[tk])
        elif tk in PUBLIC_CIK_SUPPLEMENTS:
            cik_val = int(PUBLIC_CIK_SUPPLEMENTS[tk])

        issuer_id = f"CIK{cik_val:010d}" if cik_val is not None else f"UNMAPPED_{tk}"
        security_id = f"{issuer_id}_{tk}"
        date_added = pd.to_datetime(getattr(u_row, "date_added", pd.NaT), errors="coerce") if u_row is not None else pd.NaT
        eff_from = date_added.tz_localize("UTC") if pd.notna(date_added) else pd.NaT
        # Conservative: membership effective date is treated as known at its effective date when documented;
        # unknown membership dates are kept NaT so strict PIT filters exclude rather than fabricate.
        mem_known = eff_from if pd.notna(eff_from) else pd.NaT
        sector = TICKER_TO_SECTOR.get(tk, "Unknown")
        cov = ohlcv_cov.get(tk, np.nan)
        dq = "U0_ACTIVE_SURVIVOR" if (not np.isfinite(cov) or cov >= 0.50) else "U0_SPARSE_OHLCV"

        rows.append(
            {
                "security_id": security_id,
                "issuer_id": issuer_id,
                "cik": cik_val,
                "ticker": tk,
                "ticker_valid_from": pd.Timestamp("2016-01-04T00:00:00Z"),
                "ticker_valid_to": pd.NaT,
                "exchange": "US_EQUITY_PRIMARY",
                "industry": sector,
                "sector": sector,
                "membership_effective_from": eff_from,
                "membership_effective_to": pd.NaT,
                "membership_known_at": mem_known,
                "delisting_date": pd.NaT,
                "delisting_reason": None,
                "delisting_proceeds": np.nan,
                "source": "universe_sp500+sec_company_tickers" if cik_val is not None else "event_alpha_config",
                "source_version": "v10_sec_2026-12-21",
                "source_known_at": snapshot_known_at,
                "data_quality": dq,
            }
        )

    # 2. Former S&P 500 constituents removed during 2016–2026 (from cached Wikipedia changes table)
    if chg_p.is_file():
        chg = pd.read_csv(chg_p)
        for rec in chg.itertuples(index=False):
            eff_raw = pd.to_datetime(getattr(rec, "effective_date", None), errors="coerce")
            if pd.isna(eff_raw) or eff_raw < pd.Timestamp("2016-01-01"):
                continue
            rem_tk = _norm_ticker(getattr(rec, "removed_ticker", ""))
            if not rem_tk or rem_tk in {"NAN", "NONE", ""} or rem_tk in u0_set:
                continue
            if not re.match(r"^[A-Z0-9\-]+$", rem_tk):
                continue
            cik_val = ct_map.get(rem_tk)
            issuer_id = f"CIK{cik_val:010d}" if cik_val is not None else f"UNMAPPED_{rem_tk}"
            eff_utc = eff_raw.tz_localize("UTC")
            reason = str(getattr(rec, "reason", "") or "")
            d_reason = _parse_reason_delisting(reason)
            # Never assume a removed company stopped trading on index-removal date;
            # never assign zero delisting proceeds without evidence.
            rows.append(
                {
                    "security_id": f"{issuer_id}_{rem_tk}_REM_{eff_raw.strftime('%Y%m%d')}",
                    "issuer_id": issuer_id,
                    "cik": cik_val,
                    "ticker": rem_tk,
                    "ticker_valid_from": pd.NaT,
                    "ticker_valid_to": pd.NaT,
                    "exchange": "US_EQUITY_PRIMARY",
                    "industry": "Unknown",
                    "sector": "Unknown",
                    "membership_effective_from": pd.NaT,
                    "membership_effective_to": eff_utc,
                    "membership_known_at": eff_utc,
                    "delisting_date": pd.NaT,
                    "delisting_reason": d_reason,
                    "delisting_proceeds": np.nan,
                    "source": "wikipedia_sp500_changes_cache",
                    "source_version": "v8_cache_2026-12-21",
                    "source_known_at": snapshot_known_at,
                    "data_quality": "REMOVED_MISSING_PRICE_AND_DELISTING",
                }
            )

    master = pd.DataFrame(rows, columns=list(SECURITY_MASTER_COLUMNS))
    master = master.drop_duplicates(subset=["security_id"]).reset_index(drop=True)
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        master.to_parquet(out_path, index=False)
    return master


def map_issuer_identifier(security_master: pd.DataFrame, ticker: str, asof: str | pd.Timestamp) -> str | None:
    """Map a ticker string to stable issuer_id respecting ticker validity bounds."""
    tk = _norm_ticker(ticker)
    t = pd.Timestamp(asof)
    if t.tzinfo is None:
        t = t.tz_localize("UTC")
    else:
        t = t.tz_convert("UTC")
    sub = security_master.loc[security_master["ticker"].eq(tk)].copy()
    if sub.empty:
        return None
    vf = pd.to_datetime(sub["ticker_valid_from"], utc=True, errors="coerce")
    vt = pd.to_datetime(sub["ticker_valid_to"], utc=True, errors="coerce")
    valid = (vf.isna() | vf.le(t)) & (vt.isna() | vt.gt(t))
    sub = sub.loc[valid]
    if sub.empty:
        return None
    return str(sub.iloc[0]["issuer_id"])


def apply_delisting_proceeds(
    entry_price: float,
    last_observed_price: float | None,
    delisting_proceeds: float | None,
) -> float:
    """Compute delisting total return without ever inventing zero proceeds."""
    if entry_price is None or not np.isfinite(entry_price) or entry_price <= 0:
        return float("nan")
    if delisting_proceeds is not None and np.isfinite(delisting_proceeds):
        return float(delisting_proceeds / entry_price - 1.0)
    # Missing delisting proceeds remain NaN rather than fabricating 0.0 or -1.0.
    del last_observed_price
    return float("nan")
