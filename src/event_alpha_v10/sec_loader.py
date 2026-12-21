"""Rate-limited, resumable SEC EDGAR loader for companyfacts and 10-K/10-Q submissions."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import requests

from src.event_alpha_v10.config import ROOT, V10Config, resolve_sec_user_agent

TARGET_FORMS = frozenset({"10-K", "10-Q", "10-K/A", "10-Q/A"})
EXISTING_SUBMISSIONS_DIR = ROOT / "outputs" / "event_alpha_v5" / "sec_submissions"

# Verified SEC EDGAR predecessor CIKs for U0 issuers that underwent holding-company reorganizations.
PREDECESSOR_CIKS: dict[str, tuple[int, ...]] = {
    "XOM": (34088,),     # Exxon Mobil Corp (pre-2026 holding-company reorganization)
    "BLK": (1364742,),   # BlackRock Finance, Inc. (pre-Oct-2024 reorganization)
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class _RateLimitedSession:
    def __init__(self, user_agent: str, min_interval: float = 0.13, max_retries: int = 4) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"})
        self.min_interval = float(min_interval)
        self.max_retries = int(max_retries)
        self._last_ts = 0.0

    def get_json(self, url: str) -> tuple[dict[str, Any] | None, int]:
        last_status = 0
        for attempt in range(self.max_retries):
            elapsed = time.monotonic() - self._last_ts
            if elapsed < self.min_interval:
                time.sleep(self.min_interval - elapsed)
            try:
                resp = self.session.get(url, timeout=30)
                self._last_ts = time.monotonic()
                last_status = int(resp.status_code)
                if resp.status_code == 200:
                    return resp.json(), 200
                if resp.status_code == 404:
                    return None, 404
                if resp.status_code in (429, 500, 502, 503, 504):
                    time.sleep(min(2.0 ** (attempt + 1), 16.0))
                    continue
                return None, resp.status_code
            except Exception:
                self._last_ts = time.monotonic()
                time.sleep(min(2.0 ** (attempt + 1), 16.0))
        return None, last_status


def _load_or_fetch_json(
    client: _RateLimitedSession,
    url: str,
    dest: Path,
    read_only_fallback: Path | None = None,
) -> tuple[dict[str, Any] | None, str, int]:
    """Return (payload, source_label, http_status)."""
    if dest.is_file() and dest.stat().st_size > 10:
        try:
            return json.loads(dest.read_text(encoding="utf-8")), "v10_cache", 200
        except Exception:
            pass
    if read_only_fallback is not None and read_only_fallback.is_file() and read_only_fallback.stat().st_size > 10:
        try:
            return json.loads(read_only_fallback.read_text(encoding="utf-8")), "v5_readonly_cache", 200
        except Exception:
            pass
    data, status = client.get_json(url)
    if data is not None and status == 200:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(dest)
        return data, "sec_edgar_live", 200
    return None, "missing", status


def _extract_filings_from_record(
    rec: dict[str, Any],
    cik: int,
    ticker: str,
    start_date: str,
    end_date: str,
    source_label: str,
    retrieved_at: str,
) -> list[dict[str, Any]]:
    forms = rec.get("form", [])
    accs = rec.get("accessionNumber", [])
    fdates = rec.get("filingDate", [])
    rdates = rec.get("reportDate", [""] * len(forms))
    accepts = rec.get("acceptanceDateTime", [""] * len(forms))
    n = min(len(forms), len(accs), len(fdates))
    out: list[dict[str, Any]] = []
    for i in range(n):
        fm = str(forms[i]).strip().upper()
        if fm not in TARGET_FORMS:
            continue
        fd = str(fdates[i]).strip()
        if not fd or fd < start_date or fd > end_date:
            continue
        ac = str(accepts[i]).strip() if i < len(accepts) and accepts[i] is not None else ""
        rd = str(rdates[i]).strip() if i < len(rdates) and rdates[i] is not None else ""
        out.append(
            {
                "cik": int(cik),
                "issuer_id": f"CIK{int(cik):010d}",
                "ticker": ticker,
                "accession_number": str(accs[i]).strip(),
                "form": fm,
                "is_amendment": fm.endswith("/A"),
                "filing_date": fd,
                "report_date": rd or None,
                "acceptance_utc": ac or None,
                "source": source_label,
                "retrieved_at": retrieved_at,
            }
        )
    return out


def fetch_sec_data_for_universe(
    security_master: pd.DataFrame,
    cfg: V10Config,
    refresh_missing: bool = True,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Download/cache companyfacts and submissions (2013–2026) for all U0 issuers."""
    cf_dir = cfg.sec_cache_dir / "companyfacts"
    sub_dir = cfg.sec_cache_dir / "submissions"
    cf_dir.mkdir(parents=True, exist_ok=True)
    sub_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = cfg.sec_cache_dir / "download_manifest.json"
    index_path = cfg.out_dir / "sec_filing_index.parquet"

    u0 = security_master.loc[security_master["data_quality"].str.startswith("U0_") & security_master["cik"].notna()].copy()
    u0 = u0.sort_values("ticker").reset_index(drop=True)

    user_agent = resolve_sec_user_agent()
    client = _RateLimitedSession(user_agent, cfg.sec_min_interval_sec, cfg.sec_max_retries)
    retrieved_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    start_date = f"{cfg.sec_start_year}-01-01"
    end_date = cfg.eval_end

    manifest_files: dict[str, dict[str, Any]] = {}
    if manifest_path.is_file():
        try:
            prev = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest_files = dict(prev.get("files", {}))
        except Exception:
            manifest_files = {}

    cf_ok = 0
    cf_fail: list[str] = []
    sub_ok = 0
    sub_fail: list[str] = []
    filing_rows: list[dict[str, Any]] = []
    consecutive_blocks = 0

    for idx, row in enumerate(u0.itertuples(index=False), start=1):
        cik = int(row.cik)
        tk = str(row.ticker)
        if idx == 1 or idx % 20 == 0 or idx == len(u0):
            print(f"[SEC] {idx}/{len(u0)} {tk} (CIK{cik:010d})", flush=True)

        # 1. companyfacts JSON
        cf_dest = cf_dir / f"CIK{cik:010d}.json"
        cf_url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
        if refresh_missing or cf_dest.is_file():
            cf_data, cf_src, cf_status = _load_or_fetch_json(client, cf_url, cf_dest)
        else:
            cf_data, cf_src, cf_status = None, "skipped", 0

        if cf_data is not None:
            cf_ok += 1
            consecutive_blocks = 0
            if cf_dest.is_file():
                manifest_files[f"companyfacts/CIK{cik:010d}.json"] = {
                    "cik": cik,
                    "ticker": tk,
                    "source": cf_src,
                    "size_bytes": int(cf_dest.stat().st_size),
                    "sha256": _sha256_file(cf_dest),
                    "retrieved_at": retrieved_at,
                }
        else:
            cf_fail.append(f"{tk}:{cik}:{cf_status}")
            if cf_status in (403, 429):
                consecutive_blocks += 1
                if consecutive_blocks >= 10:
                    raise RuntimeError(f"SEC EDGAR returned {consecutive_blocks} consecutive {cf_status} responses.")

        # 2. submissions JSON (include verified predecessor CIKs for holding-company reorganizations)
        ciks_for_ticker = [cik] + [pc for pc in PREDECESSOR_CIKS.get(tk, ()) if pc != cik]
        any_sub_ok = False
        for c_use in ciks_for_ticker:
            # Fetch predecessor companyfacts JSON too if missing
            if c_use != cik:
                pcf_dest = cf_dir / f"CIK{c_use:010d}.json"
                pcf_url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{c_use:010d}.json"
                if refresh_missing or pcf_dest.is_file():
                    pcf_data, pcf_src, _ = _load_or_fetch_json(client, pcf_url, pcf_dest)
                    if pcf_data is not None and pcf_dest.is_file():
                        manifest_files[f"companyfacts/CIK{c_use:010d}.json"] = {
                            "cik": c_use,
                            "ticker": tk,
                            "source": f"{pcf_src}_predecessor",
                            "size_bytes": int(pcf_dest.stat().st_size),
                            "sha256": _sha256_file(pcf_dest),
                            "retrieved_at": retrieved_at,
                        }
            sub_dest = sub_dir / f"CIK{c_use:010d}.json"
            sub_v5 = EXISTING_SUBMISSIONS_DIR / f"CIK{c_use:010d}.json"
            sub_url = f"https://data.sec.gov/submissions/CIK{c_use:010d}.json"
            sub_data, sub_src, sub_status = _load_or_fetch_json(client, sub_url, sub_dest, read_only_fallback=sub_v5)
            if sub_data is None:
                continue
            any_sub_ok = True
            recent = sub_data.get("filings", {}).get("recent", sub_data if "form" in sub_data else {})
            filing_rows.extend(_extract_filings_from_record(recent, c_use, tk, start_date, end_date, sub_src, retrieved_at))

            extra_files = sub_data.get("filings", {}).get("files", []) if "filings" in sub_data else []
            for extra in extra_files:
                fname = str(extra.get("name", "")).strip()
                f_to = str(extra.get("filingTo", "9999-99-99"))
                f_from = str(extra.get("filingFrom", "0000-00-00"))
                if not fname or f_to < start_date or f_from > end_date:
                    continue
                ex_dest = sub_dir / fname
                ex_v5 = EXISTING_SUBMISSIONS_DIR / fname
                ex_url = f"https://data.sec.gov/submissions/{fname}"
                ex_data, ex_src, _ = _load_or_fetch_json(client, ex_url, ex_dest, read_only_fallback=ex_v5)
                if ex_data is not None:
                    filing_rows.extend(_extract_filings_from_record(ex_data, c_use, tk, start_date, end_date, ex_src, retrieved_at))
        if any_sub_ok:
            sub_ok += 1
        else:
            sub_fail.append(f"{tk}:{cik}:missing")

    # Deduplicate accessions deterministically (keep earliest exact acceptance if duplicated)
    filings = pd.DataFrame(filing_rows)
    n_raw = int(len(filings))
    n_dups = 0
    if not filings.empty:
        filings["has_acc"] = filings["acceptance_utc"].notna() & filings["acceptance_utc"].astype(str).str.strip().ne("")
        filings = filings.sort_values(["accession_number", "has_acc"], ascending=[True, False])
        n_dups = int(filings.duplicated(subset=["accession_number"]).sum())
        filings = filings.drop_duplicates(subset=["accession_number"], keep="first").drop(columns=["has_acc"])
        filings = filings.sort_values(["issuer_id", "filing_date", "accession_number"]).reset_index(drop=True)
    filings.to_parquet(index_path, index=False)

    # Detect missing quarters across 2013–2026 per issuer
    expected_qtrs = pd.period_range(f"{cfg.sec_start_year}Q1", "2026Q3", freq="Q")
    missing_qtr_count = 0
    if not filings.empty:
        f_q = pd.to_datetime(filings["filing_date"], errors="coerce").dt.to_period("Q")
        for _, grp_q in f_q.groupby(filings["ticker"]):
            missing_qtr_count += len(set(expected_qtrs) - set(grp_q.dropna()))

    summary = {
        "u0_ciks_requested": int(len(u0)),
        "companyfacts_ok": cf_ok,
        "companyfacts_failed": cf_fail,
        "submissions_ok": sub_ok,
        "submissions_failed": sub_fail,
        "raw_filing_rows": n_raw,
        "duplicate_accessions_removed": n_dups,
        "unique_filings": int(len(filings)),
        "exact_acceptance_pct": round(float(filings["acceptance_utc"].notna().mean() * 100.0), 2) if not filings.empty else 0.0,
        "missing_issuer_quarters_2013_2026Q3": int(missing_qtr_count),
        "retrieved_at": retrieved_at,
    }
    manifest_payload = {"summary": summary, "files": manifest_files}
    manifest_path.write_text(json.dumps(manifest_payload, indent=2), encoding="utf-8")
    return filings, summary
