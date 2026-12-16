"""SEC EDGAR Form 4 open-market insider purchase loader (real public quarterly datasets + causal acceptance timestamps)."""

from __future__ import annotations

from datetime import datetime, time as dt_time
import io
from pathlib import Path
import time
from typing import Any
from zoneinfo import ZoneInfo
import zipfile

import numpy as np
import pandas as pd
import requests

from src.event_alpha.config import EQUITY_UNIVERSE, EventAlphaConfig

ET_TZ = ZoneInfo("America/New_York")
UTC_TZ = ZoneInfo("UTC")


def fetch_issuer_cik_map(
    user_agent: str,
    cache_path: Path = Path("outputs/event_alpha/sec_company_tickers.json"),
) -> dict[str, int]:
    """Fetch SEC CIK <-> ticker mapping from public company_tickers.json."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_path.exists():
        raw = pd.read_json(cache_path, orient="index")
    else:
        resp = requests.get(
            "https://www.sec.gov/files/company_tickers.json",
            headers={"User-Agent": user_agent},
            timeout=20,
        )
        resp.raise_for_status()
        cache_path.write_text(resp.text, encoding="utf-8")
        raw = pd.read_json(io.StringIO(resp.text), orient="index")

    mapping: dict[str, int] = {}
    for _, row in raw.iterrows():
        t = str(row["ticker"]).strip().upper()
        mapping[t] = int(row["cik_str"])
    return mapping


def _parse_sec_quarter_zip(
    raw_zip: bytes,
    cik_to_ticker: dict[int, str],
    sym_to_ticker: dict[str, str],
) -> pd.DataFrame:
    """
    Parse one SEC Form 345 quarterly ZIP into open-market Form 4/4A purchase rows only.
    Excludes gifts (G), exercises (M/C/X), awards (A), tax withholding (F), sales (S).
    """
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
        names = set(zf.namelist())
        req = {"SUBMISSION.tsv", "REPORTINGOWNER.tsv", "NONDERIV_TRANS.tsv"}
        if not req.issubset(names):
            return pd.DataFrame()

        sub = pd.read_csv(
            zf.open("SUBMISSION.tsv"),
            sep="\t",
            usecols=["ACCESSION_NUMBER", "FILING_DATE", "DATE_OF_ORIG_SUB", "DOCUMENT_TYPE", "ISSUERCIK", "ISSUERTRADINGSYMBOL"],
            low_memory=False,
        )
        sub["DOCUMENT_TYPE"] = sub["DOCUMENT_TYPE"].astype(str).str.strip().str.upper()
        sub = sub[sub["DOCUMENT_TYPE"].isin({"4", "4/A"})].copy()
        if sub.empty:
            return pd.DataFrame()

        sub["ISSUERCIK"] = pd.to_numeric(sub["ISSUERCIK"], errors="coerce")
        sub["sym_clean"] = sub["ISSUERTRADINGSYMBOL"].astype(str).str.strip().str.upper()
        sub["ticker"] = sub["ISSUERCIK"].map(cik_to_ticker)
        miss_cik = sub["ticker"].isna()
        sub.loc[miss_cik, "ticker"] = sub.loc[miss_cik, "sym_clean"].map(sym_to_ticker)
        sub = sub[sub["ticker"].notna()].copy()
        if sub.empty:
            return pd.DataFrame()

        ro = pd.read_csv(
            zf.open("REPORTINGOWNER.tsv"),
            sep="\t",
            usecols=["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNERNAME", "RPTOWNER_RELATIONSHIP"],
            low_memory=False,
        )
        # Keep primary insider per accession to prevent multi-owner co-signer inflation on same filing
        ro["RPTOWNERCIK"] = pd.to_numeric(ro["RPTOWNERCIK"], errors="coerce")
        ro = ro.dropna(subset=["RPTOWNERCIK"]).drop_duplicates(subset=["ACCESSION_NUMBER", "RPTOWNERCIK"])
        # For joint filings on the same ACCESSION_NUMBER, retain one distinct filing-owner pair or assign primary
        ro = ro.drop_duplicates(subset=["ACCESSION_NUMBER"], keep="first")

        nd = pd.read_csv(
            zf.open("NONDERIV_TRANS.tsv"),
            sep="\t",
            usecols=[
                "ACCESSION_NUMBER",
                "NONDERIV_TRANS_SK",
                "TRANS_DATE",
                "TRANS_CODE",
                "TRANS_SHARES",
                "TRANS_PRICEPERSHARE",
                "TRANS_ACQUIRED_DISP_CD",
            ],
            low_memory=False,
        )
        nd["TRANS_CODE"] = nd["TRANS_CODE"].astype(str).str.strip().str.upper()
        nd["TRANS_ACQUIRED_DISP_CD"] = nd["TRANS_ACQUIRED_DISP_CD"].astype(str).str.strip().str.upper()
        nd["TRANS_SHARES"] = pd.to_numeric(nd["TRANS_SHARES"], errors="coerce")
        nd["TRANS_PRICEPERSHARE"] = pd.to_numeric(nd["TRANS_PRICEPERSHARE"], errors="coerce")

        # Strict open-market purchase filter
        nd = nd[
            (nd["TRANS_CODE"] == "P")
            & (nd["TRANS_ACQUIRED_DISP_CD"] == "A")
            & nd["TRANS_SHARES"].gt(0.0)
            & nd["TRANS_PRICEPERSHARE"].gt(0.0)
        ].copy()
        if nd.empty:
            return pd.DataFrame()

        joined = nd.merge(sub, on="ACCESSION_NUMBER", how="inner").merge(ro, on="ACCESSION_NUMBER", how="inner")
        if joined.empty:
            return pd.DataFrame()

        joined["dollar_value"] = joined["TRANS_SHARES"] * joined["TRANS_PRICEPERSHARE"]
        f_parsed = pd.to_datetime(joined["FILING_DATE"], format="%d-%b-%Y", errors="coerce")
        miss_f = f_parsed.isna()
        if miss_f.any():
            f_parsed = f_parsed.fillna(pd.to_datetime(joined.loc[miss_f, "FILING_DATE"], errors="coerce"))
        t_parsed = pd.to_datetime(joined["TRANS_DATE"], format="%d-%b-%Y", errors="coerce")
        miss_t = t_parsed.isna()
        if miss_t.any():
            t_parsed = t_parsed.fillna(pd.to_datetime(joined.loc[miss_t, "TRANS_DATE"], errors="coerce"))
        joined["FILING_DATE"] = f_parsed.dt.normalize()
        joined["TRANS_DATE"] = t_parsed.dt.normalize()
        joined = joined.dropna(subset=["FILING_DATE", "TRANS_DATE"])
        return joined[
            [
                "ACCESSION_NUMBER",
                "NONDERIV_TRANS_SK",
                "DOCUMENT_TYPE",
                "FILING_DATE",
                "DATE_OF_ORIG_SUB",
                "TRANS_DATE",
                "ISSUERCIK",
                "ticker",
                "RPTOWNERCIK",
                "RPTOWNERNAME",
                "RPTOWNER_RELATIONSHIP",
                "TRANS_CODE",
                "TRANS_SHARES",
                "TRANS_PRICEPERSHARE",
                "dollar_value",
            ]
        ]


def fetch_sec_acceptance_map(
    ciks: list[int],
    user_agent: str,
    cache_path: Path = Path("outputs/event_alpha/sec_acceptance_map.parquet"),
) -> pd.DataFrame:
    """Fetch exact SEC EDGAR `acceptanceDateTime` timestamps for universe CIKs where available."""
    if cache_path.exists():
        return pd.read_parquet(cache_path)

    rows: list[dict[str, str]] = []
    hdr = {"User-Agent": user_agent}
    for cik in sorted(set(ciks)):
        url = f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json"
        try:
            r = requests.get(url, headers=hdr, timeout=15)
            if r.status_code != 200:
                continue
            data = r.json()
            rec = data.get("filings", {}).get("recent", {})
            accs = rec.get("accessionNumber", [])
            forms = rec.get("form", [])
            accepts = rec.get("acceptanceDateTime", [])
            for acc, fm, ac in zip(accs, forms, accepts):
                if str(fm).strip().upper() in {"4", "4/A"} and ac:
                    rows.append({"ACCESSION_NUMBER": str(acc).strip(), "acceptance_utc": str(ac).strip()})
            # Include older filing JSON pages only if they overlap >= 2016-01-01
            for extra in data.get("filings", {}).get("files", []):
                fname = extra.get("name")
                if not fname or str(extra.get("filingTo", "9999")) < "2016-01-01":
                    continue
                time.sleep(0.11)
                rx = requests.get(f"https://data.sec.gov/submissions/{fname}", headers=hdr, timeout=15)
                if rx.status_code == 200:
                    ej = rx.json()
                    for acc, fm, ac in zip(
                        ej.get("accessionNumber", []),
                        ej.get("form", []),
                        ej.get("acceptanceDateTime", []),
                    ):
                        if str(fm).strip().upper() in {"4", "4/A"} and ac:
                            rows.append({"ACCESSION_NUMBER": str(acc).strip(), "acceptance_utc": str(ac).strip()})
        except Exception:
            pass
        time.sleep(0.11)

    df = pd.DataFrame(rows).drop_duplicates(subset=["ACCESSION_NUMBER"]) if rows else pd.DataFrame(
        columns=["ACCESSION_NUMBER", "acceptance_utc"]
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(cache_path, index=False)
    return df


def resolve_amendments_and_duplicates(df: pd.DataFrame) -> pd.DataFrame:
    """
    Resolve Form 4/A amendments cleanly and remove duplicate transaction records:
    1. Exact duplicate removal on (ACCESSION_NUMBER, NONDERIV_TRANS_SK).
    2. Sort chronologically so 4/A amendments supersede prior records sharing
       (ticker, RPTOWNERCIK, TRANS_DATE, TRANS_CODE, TRANS_SHARES, TRANS_PRICEPERSHARE).
    """
    if df.empty:
        return df.copy()
    work = df.copy()
    work = work.drop_duplicates(subset=["ACCESSION_NUMBER", "NONDERIV_TRANS_SK"])
    work["is_amendment"] = work["DOCUMENT_TYPE"].astype(str).str.upper().eq("4/A").astype(int)
    work = work.sort_values(["FILING_DATE", "is_amendment", "ACCESSION_NUMBER", "NONDERIV_TRANS_SK"])
    dedup_cols = ["ticker", "RPTOWNERCIK", "TRANS_DATE", "TRANS_CODE", "TRANS_SHARES", "TRANS_PRICEPERSHARE"]
    work = work.drop_duplicates(subset=dedup_cols, keep="last").reset_index(drop=True)
    return work


def assign_causal_signal_dates(
    df: pd.DataFrame,
    trading_calendar: pd.DatetimeIndex,
    cutoff_et: dt_time = dt_time(15, 45),
) -> pd.DataFrame:
    """
    Assign strictly causal decision date (`signal_date`) when filing is known prior to market close:
    - If `acceptance_utc` is present and converts to ET < 15:45 on a trading day, signal_date = that day.
    - If `acceptance_utc` >= 15:45 ET or weekend/holiday, shift to the NEXT trading day.
    - If `acceptance_utc` is missing (only `FILING_DATE` date known), conservatively shift to the
      NEXT trading day strictly AFTER `FILING_DATE` so after-hours filings can never leak.
    """
    if df.empty:
        return df.copy()
    cal = pd.DatetimeIndex(trading_calendar).sort_values().unique()
    cal_set = set(cal)

    def _next_trading_day(d_norm: pd.Timestamp) -> pd.Timestamp | None:
        pos = cal.searchsorted(d_norm, side="right")
        return cal[pos] if pos < len(cal) else None

    def _on_or_next_trading_day(d_norm: pd.Timestamp) -> pd.Timestamp | None:
        if d_norm in cal_set:
            return d_norm
        return _next_trading_day(d_norm)

    sig_dates: list[pd.Timestamp | None] = []
    has_ts: list[bool] = []
    for _, row in df.iterrows():
        acc_str = row.get("acceptance_utc")
        if pd.notna(acc_str) and str(acc_str).strip():
            try:
                ts_utc = pd.Timestamp(str(acc_str))
                if ts_utc.tzinfo is None:
                    ts_utc = ts_utc.tz_localize(UTC_TZ)
                ts_et = ts_utc.tz_convert(ET_TZ)
                d_et = pd.Timestamp(ts_et.date())
                if d_et in cal_set and ts_et.time() < cutoff_et:
                    sig_dates.append(d_et)
                elif d_et in cal_set:
                    sig_dates.append(_next_trading_day(d_et))
                else:
                    sig_dates.append(_on_or_next_trading_day(d_et))
                has_ts.append(True)
                continue
            except Exception:
                pass
        f_dt = pd.Timestamp(row["FILING_DATE"]).normalize()
        sig_dates.append(_next_trading_day(f_dt))
        has_ts.append(False)

    out = df.copy()
    out["signal_date"] = pd.to_datetime(sig_dates)
    out["has_exact_acceptance_ts"] = has_ts
    return out.dropna(subset=["signal_date"]).sort_values(["signal_date", "ACCESSION_NUMBER"]).reset_index(drop=True)


def load_or_build_form4_purchases(
    cfg: EventAlphaConfig,
    trading_calendar: pd.DatetimeIndex,
    cache_path: Path = Path("outputs/event_alpha/sec_form4_purchases_2016_2026.parquet"),
    force_refresh: bool = False,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Download SEC quarterly Form 345 ZIPs (2016q1..2026q2), filter open-market purchases
    for our equity universe, resolve amendments/duplicates, map acceptance timestamps,
    and enforce causal signal_date assignment.
    """
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_path.exists() and not force_refresh:
        df = pd.read_parquet(cache_path)
        meta = {
            "cached": True,
            "total_purchase_rows": int(len(df)),
            "unique_filings": int(df["ACCESSION_NUMBER"].nunique()) if not df.empty else 0,
            "unique_tickers": int(df["ticker"].nunique()) if not df.empty else 0,
            "pct_exact_acceptance_ts": round(float(df["has_exact_acceptance_ts"].mean() * 100.0), 2) if not df.empty else 0.0,
            "date_min": str(pd.to_datetime(df["signal_date"]).min().date()) if not df.empty else None,
            "date_max": str(pd.to_datetime(df["signal_date"]).max().date()) if not df.empty else None,
        }
        return df, meta

    ticker_to_cik = fetch_issuer_cik_map(cfg.sec_user_agent)
    sym_to_ticker = {t: t for t in EQUITY_UNIVERSE}
    cik_to_ticker = {ticker_to_cik[t]: t for t in EQUITY_UNIVERSE if t in ticker_to_cik}

    quarters: list[str] = []
    for yr in range(2016, 2027):
        for q in range(1, 5):
            if yr == 2026 and q > 3:
                continue
            quarters.append(f"{yr}q{q}")

    hdr = {"User-Agent": cfg.sec_user_agent}
    parts: list[pd.DataFrame] = []
    q_ok: list[str] = []
    q_miss: list[str] = []
    for q in quarters:
        url = f"https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/{q}_form345.zip"
        try:
            r = requests.get(url, headers=hdr, timeout=45)
            if r.status_code == 200:
                df_q = _parse_sec_quarter_zip(r.content, cik_to_ticker, sym_to_ticker)
                if not df_q.empty:
                    parts.append(df_q)
                q_ok.append(q)
            else:
                q_miss.append(f"{q}:{r.status_code}")
        except Exception as exc:
            q_miss.append(f"{q}:{type(exc).__name__}")
        time.sleep(0.12)

    raw_df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    clean_df = resolve_amendments_and_duplicates(raw_df)

    # Enrich with exact acceptanceDateTime timestamps only for issuers with actual open-market purchases
    ciks_present = (
        sorted(clean_df["ISSUERCIK"].dropna().astype(int).unique().tolist())
        if not clean_df.empty
        else []
    )
    acc_map = fetch_sec_acceptance_map(ciks_present, cfg.sec_user_agent) if ciks_present else pd.DataFrame(columns=["ACCESSION_NUMBER", "acceptance_utc"])
    if not clean_df.empty and not acc_map.empty:
        clean_df = clean_df.merge(acc_map, on="ACCESSION_NUMBER", how="left")
    else:
        clean_df["acceptance_utc"] = np.nan

    causal_df = assign_causal_signal_dates(clean_df, trading_calendar)
    tmp = cache_path.with_suffix(".tmp.parquet")
    causal_df.to_parquet(tmp, index=False)
    tmp.replace(cache_path)

    meta = {
        "cached": False,
        "quarters_ok": len(q_ok),
        "quarters_missing": q_miss,
        "raw_filtered_rows": int(len(raw_df)),
        "post_dedup_amend_rows": int(len(clean_df)),
        "total_purchase_rows": int(len(causal_df)),
        "unique_filings": int(causal_df["ACCESSION_NUMBER"].nunique()) if not causal_df.empty else 0,
        "unique_tickers": int(causal_df["ticker"].nunique()) if not causal_df.empty else 0,
        "pct_exact_acceptance_ts": round(float(causal_df["has_exact_acceptance_ts"].mean() * 100.0), 2) if not causal_df.empty else 0.0,
        "date_min": str(pd.to_datetime(causal_df["signal_date"]).min().date()) if not causal_df.empty else None,
        "date_max": str(pd.to_datetime(causal_df["signal_date"]).max().date()) if not causal_df.empty else None,
    }
    return causal_df, meta
