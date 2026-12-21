"""Independent data-source licensing audit registry for Event Alpha V10."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DataSourceRecord:
    provider: str
    dataset: str
    source_url: str
    access_method: str
    automated_access: str
    request_limits: str
    local_storage: str
    redistribution: str
    commercial_use: str
    attribution: str
    date_checked: str
    limitations: str
    classification: str


DATA_SOURCE_REGISTRY: tuple[DataSourceRecord, ...] = (
    DataSourceRecord(
        provider="U.S. Securities and Exchange Commission (SEC)",
        dataset="EDGAR XBRL Company Facts API (companyfacts JSON)",
        source_url="https://data.sec.gov/api/xbrl/companyfacts/",
        access_method="HTTPS REST GET with descriptive User-Agent header",
        automated_access="Permitted under SEC fair-access policy",
        request_limits="Maximum 10 requests/second; descriptive User-Agent required",
        local_storage="Permitted (public-domain federal government records)",
        redistribution="Permitted (public domain; raw caches kept out of git for size hygiene)",
        commercial_use="Permitted (public domain, 17 U.S.C. § 105)",
        attribution="Cite U.S. SEC EDGAR filings and accession numbers",
        date_checked="2026-12-21",
        limitations="Historical companyfacts reflects XBRL tags as filed; amended filings require accession-level timestamp discipline; pre-2011 coverage sparse for some tags",
        classification="APPROVED_FOR_INTENDED_USE",
    ),
    DataSourceRecord(
        provider="U.S. Securities and Exchange Commission (SEC)",
        dataset="EDGAR Submissions API (filing history & acceptance timestamps)",
        source_url="https://data.sec.gov/submissions/",
        access_method="HTTPS REST GET (primary CIK JSON + historical paginated archive JSONs)",
        automated_access="Permitted under SEC fair-access policy",
        request_limits="Maximum 10 requests/second; descriptive User-Agent required",
        local_storage="Permitted (public-domain federal government records)",
        redistribution="Permitted (raw caches kept out of git)",
        commercial_use="Permitted (public domain, 17 U.S.C. § 105)",
        attribution="Cite U.S. SEC EDGAR",
        date_checked="2026-12-21",
        limitations="Older filings may occasionally lack acceptanceDateTime and require conservative filing-date end-of-day fallback",
        classification="APPROVED_FOR_INTENDED_USE",
    ),
    DataSourceRecord(
        provider="U.S. Securities and Exchange Commission (SEC)",
        dataset="SEC Financial Statement Data Sets (DERA FSDS quarterly ZIPs)",
        source_url="https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets",
        access_method="Official bulk ZIP download (not required as primary when companyfacts provides full U0 issuer history)",
        automated_access="Permitted under SEC fair-access policy",
        request_limits="Maximum 10 requests/second; descriptive User-Agent required",
        local_storage="Permitted",
        redistribution="Permitted (public domain)",
        commercial_use="Permitted",
        attribution="Cite U.S. SEC DERA Financial Statement Data Sets",
        date_checked="2026-12-21",
        limitations="Quarterly release lag; issuer-specific companyfacts + submissions chosen for targeted 121-issuer U0 coverage without downloading multi-GB unrelated filings",
        classification="APPROVED_FOR_INTENDED_USE",
    ),
    DataSourceRecord(
        provider="U.S. Securities and Exchange Commission (SEC)",
        dataset="Form 4 Insider Transactions & Form 8-K Item 2.02 local caches",
        source_url="https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/",
        access_method="Read-only local cache from Event Alpha V4/V5 (`outputs/event_alpha_v5/`)",
        automated_access="Permitted under SEC fair-access policy",
        request_limits="Maximum 10 requests/second (offline read-only in V10)",
        local_storage="Permitted (excluded from git)",
        redistribution="Permitted (public domain)",
        commercial_use="Permitted",
        attribution="Cite U.S. SEC EDGAR Form 4 / Form 8-K data sets",
        date_checked="2026-12-21",
        limitations="Existing Form 4 ZIP cache runs through 2026q1; no filings fabricated beyond cached coverage",
        classification="APPROVED_FOR_INTENDED_USE",
    ),
    DataSourceRecord(
        provider="U.S. Department of the Treasury",
        dataset="Daily Treasury Bill Rates (coupon-equivalent 3-month/4-week proxy)",
        source_url="https://home.treasury.gov/resource-center/data-chart-center/interest-rates/",
        access_method="Read-only local cache (`outputs/event_v71/rates/`)",
        automated_access="Permitted (public U.S. government data)",
        request_limits="Reasonable fair use (offline read-only in V10)",
        local_storage="Permitted",
        redistribution="Permitted (public domain)",
        commercial_use="Permitted",
        attribution="Cite U.S. Department of the Treasury",
        date_checked="2026-12-21",
        limitations="Used as conservative T-bill benchmark and cash-yield proxy minus 50 bps annual haircut with zero floor",
        classification="APPROVED_FOR_INTENDED_USE",
    ),
    DataSourceRecord(
        provider="Yahoo Finance (via `yfinance` cached exports)",
        dataset="Historical equity & ETF OHLCV (`outputs/event_alpha/ohlcv_2016_2026.parquet`, `outputs/event_v7/etf_ohlcv.parquet`, `outputs/event_alpha_v5/ohlcv_sp500_2016_2026.parquet`)",
        source_url="https://finance.yahoo.com/",
        access_method="Read-only existing local parquet caches (no new scraping in V10)",
        automated_access="Restricted by Yahoo Terms of Service for commercial/automated use",
        request_limits="Not applicable (offline cached read-only); production requires licensed vendor feed",
        local_storage="Preserved locally for non-commercial research continuity (excluded from git)",
        redistribution="Prohibited",
        commercial_use="Not cleared — requires replacement with licensed market data vendor (e.g., Polygon/CSI/Sharadar/Nasdaq Data Link) before production",
        attribution="Yahoo Finance (research cache only)",
        date_checked="2026-12-21",
        limitations="Missing delisted securities, survivorship bias, split/dividend adjustment conventions unverified against primary exchange tape; NOT approved for commercial deployment",
        classification="RESEARCH_ONLY",
    ),
    DataSourceRecord(
        provider="Wikipedia contributors",
        dataset="List of S&P 500 companies & historical constituent changes (`outputs/event_v8/data/wikipedia_sp500_changes.csv`, `outputs/event_alpha_v5/universe_sp500.csv`)",
        source_url="https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
        access_method="Read-only existing local cache",
        automated_access="Permitted via Wikimedia guidelines with User-Agent (offline read-only in V10)",
        request_limits="Offline read-only",
        local_storage="Permitted under CC BY-SA 4.0 (excluded from git)",
        redistribution="Permitted under CC BY-SA 4.0 with share-alike and attribution",
        commercial_use="Permitted under CC BY-SA 4.0 for text/table structure, but NOT authoritative S&P DJI index data",
        attribution="Wikipedia contributors, CC BY-SA 4.0",
        date_checked="2026-12-21",
        limitations="Crowdsourced history may omit announcement dates, share-class transitions, or older removals; lacks delisting returns and prices",
        classification="RESEARCH_ONLY",
    ),
    DataSourceRecord(
        provider="Third-party GitHub/community archive (unverified provenance)",
        dataset="Historical S&P 500 components CSV (`outputs/event_v8/data/S%26P%20500%20Historical%20Components%20`)",
        source_url="local cache only (upstream license unverified)",
        access_method="Read-only inspection only; NOT used for trading signals",
        automated_access="Not queried",
        request_limits="Not applicable",
        local_storage="Preserved read-only in gitignored cache",
        redistribution="Not cleared",
        commercial_use="Not cleared — S&P Dow Jones Indices constituent history is proprietary",
        attribution="Unverified",
        date_checked="2026-12-21",
        limitations="Upstream license, compilation methodology, and delisting completeness cannot be independently verified",
        classification="UNVERIFIED",
    ),
    DataSourceRecord(
        provider="Wharton Research Data Services (WRDS) via MSU Academic License",
        dataset="CRSP / Compustat / IBES / TAQ institutional databases",
        source_url="https://wrds-www.wharton.upenn.edu/",
        access_method="EXCLUDED — NOT ACCESSED",
        automated_access="PROHIBITED by university license terms",
        request_limits="Strictly blocked from this project",
        local_storage="PROHIBITED",
        redistribution="PROHIBITED",
        commercial_use="PROHIBITED under academic license",
        attribution="N/A",
        date_checked="2026-12-21",
        limitations="Explicitly excluded by project governance; zero connections, packages, credentials, or datasets used",
        classification="BLOCKED",
    ),
)


def write_license_register(path: Path) -> Path:
    """Write reports/event_v10/DATA_SOURCE_LICENSE_REGISTER.md."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Event Alpha V10 — Data Source License Register",
        "",
        "Date audited: `2026-12-21`",
        "",
        "**Mandatory Exclusion Notice:** MSU WRDS (CRSP/Compustat/IBES) is **BLOCKED** and strictly excluded from this project. No university credentials, connections, packages, or academic-licensed datasets were searched, installed, accessed, or imported.",
        "",
        "## Summary Classification",
        "",
        "| Classification | Count | Meaning |",
        "|---|---:|---|",
    ]
    counts: dict[str, int] = {}
    for rec in DATA_SOURCE_REGISTRY:
        counts[rec.classification] = counts.get(rec.classification, 0) + 1
    meanings = {
        "APPROVED_FOR_INTENDED_USE": "Public-domain official records cleared for automated research and future commercial use (subject to fair-access limits).",
        "RESEARCH_ONLY": "Preserved locally for retrospective research continuity only; NOT cleared for commercial redistribution or production trading.",
        "UNVERIFIED": "Upstream license or provenance unverified; excluded from production eligibility and primary signals.",
        "BLOCKED": "Explicitly prohibited by license or project governance; never accessed.",
    }
    for cls in ("APPROVED_FOR_INTENDED_USE", "RESEARCH_ONLY", "UNVERIFIED", "BLOCKED"):
        lines.append(f"| `{cls}` | {counts.get(cls, 0)} | {meanings[cls]} |")

    lines.extend(["", "## Detailed Dataset Audit", ""])
    for idx, rec in enumerate(DATA_SOURCE_REGISTRY, start=1):
        lines.extend(
            [
                f"### {idx}. {rec.dataset}",
                f"- **Classification:** `{rec.classification}`",
                f"- **Provider:** {rec.provider}",
                f"- **Source URL:** {rec.source_url}",
                f"- **Access method:** {rec.access_method}",
                f"- **Automated access permission:** {rec.automated_access}",
                f"- **Applicable request limits:** {rec.request_limits}",
                f"- **Local storage permission:** {rec.local_storage}",
                f"- **Redistribution restrictions:** {rec.redistribution}",
                f"- **Commercial-use permission:** {rec.commercial_use}",
                f"- **Attribution requirements:** {rec.attribution}",
                f"- **Date checked:** {rec.date_checked}",
                f"- **Unresolved limitations:** {rec.limitations}",
                "",
            ]
        )

    lines.extend(
        [
            "## Production Eligibility Separation",
            "",
            "- **Cleared inputs for fundamental alpha research & potential future commercial rebuild:** SEC EDGAR (`companyfacts`, `submissions`, Form 4, Form 8-K) and U.S. Treasury rates.",
            "- **Research-only inputs requiring replacement prior to any live/commercial use:** Yahoo Finance / `yfinance` OHLCV caches and Wikipedia S&P 500 constituent tables.",
            "- **Never used:** WRDS / CRSP / Compustat / MSU academic databases and unverified third-party constituent archives.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
