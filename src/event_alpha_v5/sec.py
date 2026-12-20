"""SEC Form 4 refresh and 8-K item 2.02 earnings timestamps for V5."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import requests

from src.event_alpha.config import EventAlphaConfig
from src.event_alpha.sec_form4 import (
    _parse_sec_quarter_zip,
    assign_causal_signal_dates,
    fetch_issuer_cik_map,
    resolve_amendments_and_duplicates,
)

SEC_ZIP_PATHS = (
    "https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/{q}_form345.zip",
    "https://www.sec.gov/files/datastandardsinnovation/data/insider-transactions-data-sets/{q}_form345.zip",
)


def _quarters() -> list[str]:
    out: list[str] = []
    for yr in range(2016, 2027):
        for q in range(1, 5):
            if yr == 2026 and q > 3:
                continue
            out.append(f"{yr}q{q}")
    return out


def download_form4_zips(
    zip_dir: Path,
    user_agent: str,
) -> tuple[dict[str, Path], list[str]]:
    zip_dir.mkdir(parents=True, exist_ok=True)
    hdr = {"User-Agent": user_agent}
    found: dict[str, Path] = {}
    missing: list[str] = []
    for q in _quarters():
        dest = zip_dir / f"{q}_form345.zip"
        if dest.exists() and dest.stat().st_size > 1000:
            found[q] = dest
            continue
        print(f"download Form 4 {q}", flush=True)
        ok = False
        last_status = "none"
        for tmpl in SEC_ZIP_PATHS:
            url = tmpl.format(q=q)
            try:
                r = requests.get(url, headers=hdr, timeout=60)
                last_status = str(r.status_code)
                if r.status_code == 200 and r.content[:2] == b"PK":
                    dest.write_bytes(r.content)
                    found[q] = dest
                    ok = True
                    break
            except Exception as exc:
                last_status = type(exc).__name__
            time.sleep(0.12)
        if not ok:
            missing.append(f"{q}:{last_status}")
        time.sleep(0.12)
    return found, missing


def _submission_paths(cik: int, cache_dir: Path, user_agent: str) -> list[dict[str, Any]]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    hdr = {"User-Agent": user_agent}
    root = cache_dir / f"CIK{int(cik):010d}.json"
    payloads: list[dict[str, Any]] = []
    if root.exists():
        data = json.loads(root.read_text(encoding="utf-8"))
    else:
        r = requests.get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json", headers=hdr, timeout=20)
        time.sleep(0.11)
        if r.status_code != 200:
            return []
        root.write_text(r.text, encoding="utf-8")
        data = r.json()
    payloads.append(data.get("filings", {}).get("recent", data if "form" in data else {}))
    files = data.get("filings", {}).get("files", []) if "filings" in data else []
    for extra in files:
        fname = extra.get("name")
        if not fname or str(extra.get("filingTo", "9999")) < "2016-01-01":
            continue
        extra_path = cache_dir / fname
        if extra_path.exists():
            ej = json.loads(extra_path.read_text(encoding="utf-8"))
        else:
            rx = requests.get(f"https://data.sec.gov/submissions/{fname}", headers=hdr, timeout=20)
            time.sleep(0.11)
            if rx.status_code != 200:
                continue
            extra_path.write_text(rx.text, encoding="utf-8")
            ej = rx.json()
        payloads.append(ej)
    return payloads


def crawl_submissions(
    cik_to_ticker: dict[int, str],
    user_agent: str,
    cache_dir: Path = Path("outputs/event_alpha_v5/sec_submissions"),
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (form4_acceptance_map, earnings_8k_events)."""
    acc_rows: list[dict[str, str]] = []
    earn_rows: list[dict[str, Any]] = []
    items_cik = sorted(cik_to_ticker.items())
    for i, (cik, ticker) in enumerate(items_cik, start=1):
        if i == 1 or i % 25 == 0 or i == len(items_cik):
            print(f"SEC submissions {i}/{len(items_cik)} {ticker}", flush=True)
        try:
            payloads = _submission_paths(int(cik), cache_dir, user_agent)
        except Exception:
            continue
        for rec in payloads:
            forms = rec.get("form", [])
            accs = rec.get("accessionNumber", [])
            accepts = rec.get("acceptanceDateTime", [])
            items = rec.get("items", [""] * len(forms))
            filing_dates = rec.get("filingDate", [""] * len(forms))
            n = min(len(forms), len(accs), len(accepts))
            for i in range(n):
                fm = str(forms[i]).strip().upper()
                acc = str(accs[i]).strip()
                ac = str(accepts[i]).strip() if accepts[i] is not None else ""
                if fm in {"4", "4/A"} and ac:
                    acc_rows.append({"ACCESSION_NUMBER": acc, "acceptance_utc": ac})
                item_str = str(items[i]) if i < len(items) and items[i] is not None else ""
                if fm in {"8-K", "8-K/A"} and "2.02" in item_str:
                    earn_rows.append(
                        {
                            "ticker": ticker,
                            "cik": int(cik),
                            "ACCESSION_NUMBER": acc,
                            "FILING_DATE": filing_dates[i] if i < len(filing_dates) else None,
                            "acceptance_utc": ac or None,
                            "items": item_str,
                            "form": fm,
                        }
                    )
    acc = (
        pd.DataFrame(acc_rows).drop_duplicates(subset=["ACCESSION_NUMBER"])
        if acc_rows
        else pd.DataFrame(columns=["ACCESSION_NUMBER", "acceptance_utc"])
    )
    earn = pd.DataFrame(earn_rows)
    if not earn.empty:
        earn = earn.drop_duplicates(subset=["ACCESSION_NUMBER"]).reset_index(drop=True)
    return acc, earn


def build_form4_purchases(
    universe_tickers: list[str],
    trading_calendar: pd.DatetimeIndex,
    cfg: EventAlphaConfig,
    cik_overrides: dict[str, int] | None = None,
    zip_dir: Path = Path("outputs/event_alpha_v5/sec_zips"),
    cache_path: Path = Path("outputs/event_alpha_v5/sec_form4_purchases.parquet"),
    submissions_dir: Path = Path("outputs/event_alpha_v5/sec_submissions"),
    force_refresh: bool = False,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_path.exists() and not force_refresh:
        df = pd.read_parquet(cache_path)
        meta = {
            "cached": True,
            "total_purchase_rows": int(len(df)),
            "date_min": str(pd.to_datetime(df["signal_date"]).min().date()) if not df.empty else None,
            "date_max": str(pd.to_datetime(df["signal_date"]).max().date()) if not df.empty else None,
        }
        return df, meta

    ticker_to_cik = fetch_issuer_cik_map(cfg.sec_user_agent)
    if cik_overrides:
        ticker_to_cik.update({k: int(v) for k, v in cik_overrides.items() if pd.notna(v)})
    tickers = [t for t in universe_tickers if t in ticker_to_cik or t.replace("-", ".") in ticker_to_cik]
    # Yahoo uses BRK-B; SEC map often uses BRK-B or BRK.B
    sym_to_ticker: dict[str, str] = {}
    cik_to_ticker: dict[int, str] = {}
    for t in universe_tickers:
        cik = ticker_to_cik.get(t) or ticker_to_cik.get(t.replace("-", "."))
        if cik is None:
            continue
        cik_to_ticker[int(cik)] = t
        sym_to_ticker[t] = t
        sym_to_ticker[t.replace("-", ".")] = t
        sym_to_ticker[t.replace("-", "")] = t

    zips, missing = download_form4_zips(zip_dir, cfg.sec_user_agent)
    parts: list[pd.DataFrame] = []
    for q, path in zips.items():
        df_q = _parse_sec_quarter_zip(path.read_bytes(), cik_to_ticker, sym_to_ticker)
        if not df_q.empty:
            parts.append(df_q)
    raw_df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    clean_df = resolve_amendments_and_duplicates(raw_df) if not raw_df.empty else raw_df

    acc_map, earn = crawl_submissions(cik_to_ticker, cfg.sec_user_agent, submissions_dir)
    earn_path = cache_path.parent / "earnings_8k.parquet"
    if not earn.empty:
        earn.to_parquet(earn_path, index=False)
    else:
        pd.DataFrame(
            columns=["ticker", "cik", "ACCESSION_NUMBER", "FILING_DATE", "acceptance_utc", "items", "form"]
        ).to_parquet(earn_path, index=False)

    # Merge previously cached V4 acceptance timestamps when present.
    old_acc = Path("outputs/event_alpha/sec_acceptance_map.parquet")
    if old_acc.exists():
        prev = pd.read_parquet(old_acc)
        acc_map = pd.concat([prev, acc_map], ignore_index=True).drop_duplicates(subset=["ACCESSION_NUMBER"], keep="last")

    if not clean_df.empty and not acc_map.empty:
        clean_df = clean_df.merge(acc_map, on="ACCESSION_NUMBER", how="left")
    elif not clean_df.empty:
        clean_df["acceptance_utc"] = np.nan

    causal_df = assign_causal_signal_dates(clean_df, trading_calendar) if not clean_df.empty else clean_df
    tmp = cache_path.with_suffix(".tmp.parquet")
    causal_df.to_parquet(tmp, index=False)
    tmp.replace(cache_path)
    meta = {
        "cached": False,
        "quarters_ok": sorted(zips),
        "quarters_missing": missing,
        "n_ciks": len(cik_to_ticker),
        "n_universe": len(universe_tickers),
        "n_mapped": len(tickers),
        "total_purchase_rows": int(len(causal_df)),
        "unique_tickers": int(causal_df["ticker"].nunique()) if not causal_df.empty else 0,
        "pct_exact_acceptance_ts": round(float(causal_df["has_exact_acceptance_ts"].mean() * 100.0), 2)
        if not causal_df.empty
        else 0.0,
        "date_min": str(pd.to_datetime(causal_df["signal_date"]).min().date()) if not causal_df.empty else None,
        "date_max": str(pd.to_datetime(causal_df["signal_date"]).max().date()) if not causal_df.empty else None,
        "n_earnings_8k": int(len(earn)),
    }
    return causal_df, meta


def load_earnings_8k(
    trading_calendar: pd.DatetimeIndex,
    cache_path: Path = Path("outputs/event_alpha_v5/earnings_8k.parquet"),
) -> pd.DataFrame:
    if not cache_path.exists():
        return pd.DataFrame(columns=["ticker", "signal_date", "acceptance_utc", "ACCESSION_NUMBER"])
    raw = pd.read_parquet(cache_path)
    if raw.empty:
        return raw
    work = raw.rename(columns={"FILING_DATE": "FILING_DATE"}).copy()
    if "FILING_DATE" not in work.columns:
        work["FILING_DATE"] = pd.NaT
    work["FILING_DATE"] = pd.to_datetime(work["FILING_DATE"], errors="coerce")
    causal = assign_causal_signal_dates(work, trading_calendar)
    return causal
