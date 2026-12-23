"""Verified SEC EDGAR 8-K Item 2.02 EX-99.1 discovery, rate-limited client & immutable cache."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import requests
from bs4 import BeautifulSoup

from src.event_alpha_v12.config import ERA_WINDOWS, V12Config, resolve_sec_user_agent
from src.event_alpha_v12.text_normalization import sha256_bytes

VALID_EX99_TYPES = frozenset({"EX-99.1", "EX-99.01"})
EXCLUDED_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".xml", ".xsd", ".zip", ".pdf", ".xls", ".xlsx")


class SecRateLimitPaused(RuntimeError):
    """Raised when SEC EDGAR returns persistent 403 or 429 responses."""


class SecDocumentClient:
    """Single rate-limited HTTP client for all SEC EDGAR index and exhibit requests."""

    def __init__(
        self,
        user_agent: str | None = None,
        min_interval_sec: float = 0.25,
        max_retries: int = 3,
        backoff_base_sec: float = 1.5,
        timeout_sec: float = 25.0,
        session: Any | None = None,
    ) -> None:
        self.user_agent = user_agent or resolve_sec_user_agent()
        self.min_interval_sec = max(0.25, float(min_interval_sec))
        self.max_retries = int(max_retries)
        self.backoff_base_sec = float(backoff_base_sec)
        self.timeout_sec = float(timeout_sec)
        self._last_request_ts = 0.0
        self.request_count = 0
        self.consecutive_block_errors = 0
        self.session = session or requests.Session()
        if hasattr(self.session, "headers"):
            self.session.headers.update({
                "User-Agent": self.user_agent,
                "Accept-Encoding": "gzip, deflate",
            })

    def _throttle(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_request_ts
        if elapsed < self.min_interval_sec:
            time.sleep(self.min_interval_sec - elapsed)
        self._last_request_ts = time.monotonic()

    def get_bytes(self, url: str) -> tuple[bytes | None, int, str]:
        """Fetch raw bytes strictly through the rate limiter with backoff and Retry-After."""
        last_status = 0
        last_error = ""
        for attempt in range(self.max_retries + 1):
            self._throttle()
            self.request_count += 1
            try:
                resp = self.session.get(url, timeout=self.timeout_sec)
                last_status = int(resp.status_code)
                if last_status == 200:
                    self.consecutive_block_errors = 0
                    return resp.content, 200, ""
                if last_status in (403, 429):
                    self.consecutive_block_errors += 1
                    retry_after_raw = resp.headers.get("Retry-After", "") if hasattr(resp, "headers") else ""
                    try:
                        wait = max(self.backoff_base_sec * (2 ** attempt), float(retry_after_raw))
                    except (TypeError, ValueError):
                        wait = self.backoff_base_sec * (2 ** attempt)
                    last_error = f"HTTP_{last_status}"
                    if self.consecutive_block_errors >= 5 or attempt >= self.max_retries:
                        raise SecRateLimitPaused(
                            f"SEC paused after persistent HTTP {last_status} on {url} "
                            f"(consecutive={self.consecutive_block_errors})"
                        )
                    time.sleep(min(wait, 30.0))
                    continue
                if 500 <= last_status < 600 and attempt < self.max_retries:
                    time.sleep(min(self.backoff_base_sec * (2 ** attempt), 15.0))
                    last_error = f"HTTP_{last_status}"
                    continue
                return None, last_status, f"HTTP_{last_status}"
            except SecRateLimitPaused:
                raise
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {str(exc)[:120]}"
                if attempt < self.max_retries:
                    time.sleep(min(self.backoff_base_sec * (2 ** attempt), 15.0))
                    continue
        return None, last_status, last_error


def parse_filing_index_html(html: str | bytes) -> dict[str, Any]:
    """Parse official SEC EDGAR {accession}-index.htm metadata and document table."""
    if isinstance(html, bytes):
        html = html.decode("utf-8", errors="replace")
    soup = BeautifulSoup(html, "html.parser")
    text_all = soup.get_text(" ", strip=True)

    form_match = re.search(r"Form\s+(8-K(?:/A)?)\b", text_all, re.I)
    form_type = form_match.group(1).upper() if form_match else ""
    # Parse infoHead items if present
    has_item_202 = False
    for div in soup.find_all("div", class_="info"):
        dt = div.get_text(" ", strip=True)
        if re.search(r"\b2\.02\b", dt):
            has_item_202 = True
    if not has_item_202 and re.search(r"Item\s+2\.02\b", text_all, re.I):
        has_item_202 = True

    acc_match = re.search(r"(\d{10}-\d{2}-\d{6})", text_all)
    index_acc = acc_match.group(1) if acc_match else ""

    docs: list[dict[str, str]] = []
    for table in soup.find_all("table", class_=re.compile(r"tableFile", re.I)):
        header_row = table.find("tr")
        if header_row is None:
            continue
        headers = [th.get_text(" ", strip=True).lower() for th in header_row.find_all(["th", "td"])]
        if "type" not in headers or "document" not in headers:
            continue
        # Use exact Document Format Files table (skip Data Files if separate)
        for tr in table.find_all("tr")[1:]:
            cells = tr.find_all("td")
            if len(cells) < 4:
                continue
            seq = cells[0].get_text(" ", strip=True)
            desc = cells[1].get_text(" ", strip=True)
            doc_cell = cells[2]
            link = doc_cell.find("a")
            href = str(link.get("href", "")).strip() if link else ""
            doc_name = doc_cell.get_text(" ", strip=True).split()[0] if doc_cell.get_text(" ", strip=True) else ""
            doc_type = cells[3].get_text(" ", strip=True).upper()
            size = cells[4].get_text(" ", strip=True) if len(cells) >= 5 else ""
            docs.append({
                "seq": seq,
                "description": desc,
                "document": doc_name,
                "href": href,
                "type": doc_type,
                "size": size,
            })

    return {
        "form_type": form_type,
        "has_item_202": has_item_202,
        "index_accession": index_acc,
        "documents": docs,
    }


def select_verified_ex99_1(parsed_index: dict[str, Any]) -> tuple[dict[str, str] | None, str, list[dict[str, str]]]:
    """Select verified EX-99.1 HTML exhibit strictly by SEC document Type field.

    Never selects solely by filename pattern ('99' or 'release').
    Returns (selected_doc_or_None, status_code, all_candidates).
    """
    docs = parsed_index.get("documents", [])
    if not docs:
        return None, "NO_DOCUMENT_TABLE", []

    form_type = str(parsed_index.get("form_type", "")).upper()
    if form_type and form_type not in {"8-K", "8-K/A"}:
        return None, f"INVALID_FORM_{form_type}", []

    if not parsed_index.get("has_item_202", False):
        return None, "MISSING_ITEM_202", []

    verified: list[dict[str, str]] = []
    for doc in docs:
        dtype = str(doc.get("type", "")).upper().strip()
        dname = str(doc.get("document", "")).lower().strip()
        if dtype not in VALID_EX99_TYPES:
            continue
        if dname.endswith(EXCLUDED_EXTENSIONS):
            continue
        if not dname.endswith((".htm", ".html", ".txt")):
            continue
        verified.append(doc)

    if not verified:
        return None, "NO_VERIFIED_EXHIBIT", []

    if len(verified) == 1:
        return verified[0], "VERIFIED_EX99_1", verified

    # Multiple EX-99.1 entries: prefer HTML over TXT, then earnings/release description, then lowest seq.
    def _rank(d: dict[str, str]) -> tuple[int, int, int]:
        is_html = 0 if d.get("document", "").lower().endswith((".htm", ".html")) else 1
        desc_hit = 0 if re.search(r"earnings|results|press|release|financial", d.get("description", ""), re.I) else 1
        try:
            seq_num = int(re.sub(r"\D", "", d.get("seq", "")) or 999)
        except ValueError:
            seq_num = 999
        return (is_html, desc_hit, seq_num)

    verified_sorted = sorted(verified, key=_rank)
    return verified_sorted[0], "AMBIGUOUS_EXHIBITS", verified_sorted


def _resolve_doc_url(cik: int, accession: str, doc: dict[str, str]) -> str:
    href = str(doc.get("href", "")).strip()
    if href.startswith("/Archives/"):
        # Strip inline XBRL viewer prefix if present (/ix?doc=/Archives/...)
        return f"https://www.sec.gov{href}"
    if "/ix?doc=" in href:
        real = href.split("/ix?doc=", 1)[1]
        return f"https://www.sec.gov{real}"
    acc_clean = accession.replace("-", "")
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc_clean}/{doc['document']}"


def select_pilot_manifest(
    e8k_path: Path,
    universe_path: Path,
    pit_snapshots_path: Path | None = None,
    n_docs: int = 120,
    seed: int = 42,
) -> pd.DataFrame:
    """Deterministic stratified pilot sample across 4 eras, sectors, and chronological issuers.

    Avoids alphabetical bias and stock-return peeking. Selects multiple chronological
    filings per issuer per era so same-fiscal-year revision alignment can be evaluated.
    """
    e8k = pd.read_parquet(e8k_path).copy()
    univ = pd.read_csv(universe_path).copy()
    sector_map = dict(zip(univ["ticker"].astype(str), univ["sector"].astype(str)))

    e8k["ticker"] = e8k["ticker"].astype(str)
    e8k["cik"] = pd.to_numeric(e8k["cik"], errors="coerce")
    e8k = e8k.dropna(subset=["cik"]).copy()
    e8k["cik"] = e8k["cik"].astype(int)
    e8k["filing_date"] = pd.to_datetime(e8k["FILING_DATE"], errors="coerce")
    e8k["items"] = e8k["items"].astype(str)
    e8k["form"] = e8k["form"].astype(str).str.upper()

    # Strictly 8-K / 8-K/A with Item 2.02 inside 2016–2026
    e8k = e8k.loc[
        e8k["form"].isin({"8-K", "8-K/A"})
        & e8k["items"].str.contains(r"\b2\.02\b", regex=True, na=False)
        & (e8k["filing_date"] >= "2016-01-01")
        & (e8k["filing_date"] <= "2026-12-14")
    ].copy()
    e8k["sector"] = e8k["ticker"].map(sector_map).fillna("Unknown")
    e8k["issuer_id"] = "CIK" + e8k["cik"].astype(str).str.zfill(10)

    # Restrict to U0 original 121-name universe if available (for comparability with V10/V11)
    if pit_snapshots_path is not None and pit_snapshots_path.is_file():
        pit = pd.read_parquet(pit_snapshots_path, columns=["ticker", "sector"])
        u0_tickers = set(pit["ticker"].astype(str).unique())
        u0_sector = dict(zip(pit["ticker"].astype(str), pit["sector"].astype(str)))
        e8k_u0 = e8k.loc[e8k["ticker"].isin(u0_tickers)].copy()
        if not e8k_u0.empty:
            e8k = e8k_u0
            e8k["sector"] = e8k["ticker"].map(u0_sector).fillna(e8k["sector"])

    def _assign_era(dt: pd.Timestamp) -> str:
        s = dt.strftime("%Y-%m-%d")
        for label, lo, hi in ERA_WINDOWS:
            if lo <= s <= hi:
                return label
        return "OTHER"

    e8k["era"] = e8k["filing_date"].apply(_assign_era)
    e8k = e8k.loc[e8k["era"] != "OTHER"].copy()

    # Keep issuers with >= 2 filings in every one of the 4 eras so revision matching works across eras.
    era_counts = e8k.groupby(["ticker", "era"])["ACCESSION_NUMBER"].nunique().unstack(fill_value=0)
    full_eras = [ew[0] for ew in ERA_WINDOWS]
    for er in full_eras:
        if er not in era_counts.columns:
            era_counts[er] = 0
    eligible_tickers = sorted(era_counts.loc[(era_counts[full_eras] >= 2).all(axis=1)].index.tolist())

    rng = np.random.default_rng(seed)
    # Target 15 issuers × 2 filings × 4 eras = 120 docs (stratified across sectors, non-alphabetical).
    filings_per_era = 2
    n_issuers_target = max(1, n_docs // (filings_per_era * len(full_eras)))

    elig_meta = (
        e8k.loc[e8k["ticker"].isin(eligible_tickers), ["ticker", "sector"]]
        .drop_duplicates("ticker")
        .sort_values("ticker")
    )
    # Shuffle within each sector using seed=42, then round-robin pick sectors for diversity.
    sector_buckets: dict[str, list[str]] = {}
    for sec, grp in elig_meta.groupby("sector", sort=True):
        tks = grp["ticker"].tolist()
        perm = rng.permutation(len(tks))
        sector_buckets[str(sec)] = [tks[i] for i in perm]

    sec_order = list(sector_buckets.keys())
    sec_order = [sec_order[i] for i in rng.permutation(len(sec_order))]

    chosen_tickers: list[str] = []
    idx = 0
    while len(chosen_tickers) < n_issuers_target and any(sector_buckets.values()):
        sec = sec_order[idx % len(sec_order)]
        if sector_buckets[sec]:
            chosen_tickers.append(sector_buckets[sec].pop(0))
        idx += 1

    # For each chosen issuer and each era, pick 2 consecutive chronological filings starting at a seeded offset.
    selected_parts: list[pd.DataFrame] = []
    for tk in chosen_tickers:
        tk_df = e8k.loc[e8k["ticker"] == tk].sort_values(["filing_date", "ACCESSION_NUMBER"])
        for er in full_eras:
            er_df = tk_df.loc[tk_df["era"] == er].reset_index(drop=True)
            if len(er_df) < filings_per_era:
                selected_parts.append(er_df)
            else:
                max_start = len(er_df) - filings_per_era
                start_i = int(rng.integers(0, max_start + 1))
                selected_parts.append(er_df.iloc[start_i:start_i + filings_per_era])

    manifest = pd.concat(selected_parts, ignore_index=True) if selected_parts else pd.DataFrame()
    if not manifest.empty:
        manifest = manifest.rename(columns={
            "ACCESSION_NUMBER": "accession_number",
            "FILING_DATE": "filing_date_str",
        })
        manifest["sample_stage"] = "PILOT"
        manifest["universe"] = "U0"
        manifest = manifest[
            [
                "issuer_id", "ticker", "cik", "sector", "accession_number",
                "form", "items", "filing_date", "acceptance_utc", "era",
                "sample_stage", "universe",
            ]
        ].sort_values(["era", "ticker", "filing_date"]).reset_index(drop=True)
    return manifest


def _load_download_state(state_path: Path) -> dict[str, Any]:
    if state_path.is_file():
        try:
            return json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"completed": {}, "paused": False, "pause_reason": ""}


def _save_download_state(state_path: Path, state: dict[str, Any]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")


def fetch_and_cache_exhibit(
    row: dict[str, Any],
    client: SecDocumentClient,
    cache_dir: Path,
    state: dict[str, Any],
) -> dict[str, Any]:
    """Fetch, verify via document-type table, and immutably cache one 8-K exhibit.

    Reuses cache immediately if accession already exists on disk (no duplicate downloads).
    """
    acc = str(row["accession_number"]).strip()
    acc_clean = acc.replace("-", "")
    cik = int(row["cik"])
    entry_dir = cache_dir / acc_clean
    meta_path = entry_dir / "meta.json"

    # Immutable cache hit check
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        state["completed"][acc] = meta.get("status", "CACHED")
        meta["cache_hit"] = True
        return meta

    entry_dir.mkdir(parents=True, exist_ok=True)
    idx_url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc_clean}/{acc}-index.htm"
    idx_bytes, idx_status, idx_err = client.get_bytes(idx_url)
    if idx_bytes is None or idx_status != 200:
        meta = {
            "accession_number": acc,
            "cik": cik,
            "ticker": row.get("ticker", ""),
            "issuer_id": row.get("issuer_id", ""),
            "acceptance_timestamp": str(row.get("acceptance_utc", "")),
            "status": f"INDEX_ERROR_{idx_err or idx_status}",
            "source_document": "",
            "source_hash": "",
            "index_hash": "",
            "form_verified": "",
            "item_202_verified": False,
            "candidate_count": 0,
            "cache_hit": False,
        }
        state["completed"][acc] = meta["status"]
        return meta

    idx_hash = sha256_bytes(idx_bytes)
    (entry_dir / "index.htm").write_bytes(idx_bytes)
    parsed_idx = parse_filing_index_html(idx_bytes)
    selected, status, candidates = select_verified_ex99_1(parsed_idx)

    meta: dict[str, Any] = {
        "accession_number": acc,
        "cik": cik,
        "ticker": row.get("ticker", ""),
        "issuer_id": row.get("issuer_id", ""),
        "acceptance_timestamp": str(row.get("acceptance_utc", "")),
        "status": status,
        "source_document": "",
        "source_type": "",
        "source_hash": "",
        "index_hash": idx_hash,
        "form_verified": parsed_idx.get("form_type", ""),
        "item_202_verified": bool(parsed_idx.get("has_item_202", False)),
        "candidate_count": len(candidates),
        "candidates": [c.get("document", "") for c in candidates],
        "cache_hit": False,
    }

    if selected is not None:
        ex_url = _resolve_doc_url(cik, acc, selected)
        ex_bytes, ex_status, ex_err = client.get_bytes(ex_url)
        if ex_bytes is not None and ex_status == 200:
            ex_hash = sha256_bytes(ex_bytes)
            doc_file = re.sub(r"[^A-Za-z0-9._-]", "_", selected["document"])
            (entry_dir / f"exhibit_{doc_file}").write_bytes(ex_bytes)
            meta["source_document"] = selected["document"]
            meta["source_type"] = selected.get("type", "")
            meta["source_hash"] = ex_hash
            meta["cached_exhibit_path"] = str(entry_dir / f"exhibit_{doc_file}")
        else:
            meta["status"] = f"EXHIBIT_ERROR_{ex_err or ex_status}"

    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True), encoding="utf-8")
    state["completed"][acc] = meta["status"]
    return meta


def fetch_manifest(
    manifest: pd.DataFrame,
    cfg: V12Config,
    client: SecDocumentClient | None = None,
) -> tuple[list[dict[str, Any]], bool, str]:
    """Fetch all documents in manifest with resume support and persistent 403/429 pause.

    Returns (metadata_list, paused_flag, pause_reason).
    """
    state_path = cfg.out_dir / "download_state.json"
    state = _load_download_state(state_path)
    if client is None:
        client = SecDocumentClient(
            min_interval_sec=cfg.sec_min_interval_sec,
            max_retries=cfg.sec_max_retries,
            backoff_base_sec=cfg.sec_backoff_base_sec,
            timeout_sec=cfg.sec_timeout_sec,
        )

    metas: list[dict[str, Any]] = []
    paused = False
    pause_reason = ""
    for i, row in enumerate(manifest.to_dict(orient="records")):
        try:
            meta = fetch_and_cache_exhibit(row, client, cfg.sec_cache_dir, state)
            metas.append(meta)
        except SecRateLimitPaused as exc:
            paused = True
            pause_reason = str(exc)
            state["paused"] = True
            state["pause_reason"] = pause_reason
            break
        if (i + 1) % 10 == 0:
            _save_download_state(state_path, state)

    _save_download_state(state_path, state)
    return metas, paused, pause_reason
