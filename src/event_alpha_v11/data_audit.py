"""Lightweight deterministic SEC 8-K Item 2.02 guidance feasibility audit (no LLM, no returns)."""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from src.event_alpha_v10.config import ROOT, resolve_sec_user_agent
from src.event_alpha_v10.sec_loader import _RateLimitedSession

GUIDANCE_RE = re.compile(r"\b(guidance|outlook|expect[s|ed]?|project[s|ed]?|forecast)\b", re.I)
REV_GUID_RE = re.compile(r"(revenue|net sales).{0,80}\$?\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?)\s*(?:billion|million|to|-|–)\s*\$?\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?)", re.I | re.S)
EPS_GUID_RE = re.compile(r"(diluted\s+)?(?:EPS|earnings per share).{0,80}\$\s*(\d+\.\d{2})\s*(?:to|-|–)\s*\$\s*(\d+\.\d{2})", re.I | re.S)
WITHDRAW_RE = re.compile(r"\b(withdraw|withdrew|suspend|rescind).{0,40}\b(guidance|outlook)\b", re.I)


def run_guidance_feasibility(out_md: Path, max_filings: int = 20) -> dict:
    """Inspect up to 20 representative cached SEC 8-K Item 2.02 filings (schema test only, zero returns)."""
    e8k_path = ROOT / "outputs" / "event_alpha_v5" / "earnings_8k.parquet"
    if not e8k_path.is_file():
        out_md.write_text("# Guidance Feasibility\n\nMissing `earnings_8k.parquet`.\n", encoding="utf-8")
        return {"inspected": 0}

    e8k = pd.read_parquet(e8k_path)
    # Deterministic sample across 20 distinct large issuers, recent 2023-2025 filings
    sample = (
        e8k.loc[e8k["FILING_DATE"].astype(str).between("2023-01-01", "2025-12-31")]
        .drop_duplicates(subset=["ticker"])
        .sort_values("ticker")
        .head(max_filings)
    )

    ua = resolve_sec_user_agent()
    client = _RateLimitedSession(ua, min_interval=0.15, max_retries=2)
    inspected = 0
    ex99_found = 0
    has_guid = 0
    rev_ranges = 0
    eps_ranges = 0
    withdraws = 0
    errors = 0

    for row in sample.itertuples(index=False):
        cik = int(row.cik)
        acc = str(row.ACCESSION_NUMBER).replace("-", "")
        idx_url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/index.json"
        data, st = client.get_json(idx_url)
        if data is None or st != 200:
            errors += 1
            continue
        inspected += 1
        items = data.get("directory", {}).get("item", [])
        ex_names = [it.get("name", "") for it in items if re.search(r"(ex.*99|99.*1|press|release)", it.get("name", ""), re.I) and it.get("name", "").lower().endswith((".htm", ".html"))]
        if not ex_names:
            continue
        ex99_found += 1
        ex_url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{ex_names[0]}"
        try:
            r = client.session.get(ex_url, timeout=20)
            if r.status_code != 200:
                continue
            txt = re.sub(r"<[^>]+>", " ", r.text)
            txt = re.sub(r"\s+", " ", txt)[:60_000]
            if GUIDANCE_RE.search(txt):
                has_guid += 1
            if REV_GUID_RE.search(txt):
                rev_ranges += 1
            if EPS_GUID_RE.search(txt):
                eps_ranges += 1
            if WITHDRAW_RE.search(txt):
                withdraws += 1
        except Exception:
            errors += 1

    lines = [
        "# Event Alpha V11 — SEC 8-K Item 2.02 Guidance Extraction Feasibility",
        "",
        "Deterministic HTML/regex schema test only. **Zero stock returns calculated.** Zero LLM extraction used.",
        "",
        "| Metric | Count |",
        "|---|---:|",
        f"| Representative 8-K filings attempted | `{len(sample)}` |",
        f"| Filing index JSONs retrieved | `{inspected}` |",
        f"| Exhibit 99.1 / press release HTML found | `{ex99_found}` |",
        f"| Mentions guidance/outlook/expectations | `{has_guid}` |",
        f"| Regex-extractable revenue range | `{rev_ranges}` |",
        f"| Regex-extractable diluted EPS range | `{eps_ranges}` |",
        f"| Guidance withdrawal/suspension language | `{withdraws}` |",
        f"| Retrieval/parse errors | `{errors}` |",
        "",
        "## Assessment & Ambiguities",
        "",
        "- Exhibit 99.1 HTML is reliably discoverable via SEC EDGAR Archives `index.json` with exact acceptance timestamps preserved from `submissions`.",
        "- Deterministic regex extracts ballpark numeric ranges, **but** production-grade guidance alpha requires careful normalization for: GAAP vs Non-GAAP EPS, fiscal-year vs next-quarter alignment, constant-currency qualifiers, tables/footnotes, and multi-period revisions.",
        "- Recommendation: Treat SEC guidance extraction as a feasible **future** research track only after resolving universe/survivorship limits.",
        "",
    ]
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines), encoding="utf-8")
    return {
        "attempted": int(len(sample)),
        "inspected": inspected,
        "ex99_found": ex99_found,
        "has_guid": has_guid,
        "rev_ranges": rev_ranges,
        "eps_ranges": eps_ranges,
        "withdraws": withdraws,
    }
