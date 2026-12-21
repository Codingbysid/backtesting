# Event Alpha V10 — Data Source License Register

Date audited: `2026-12-21`

**Mandatory Exclusion Notice:** MSU WRDS (CRSP/Compustat/IBES) is **BLOCKED** and strictly excluded from this project. No university credentials, connections, packages, or academic-licensed datasets were searched, installed, accessed, or imported.

## Summary Classification

| Classification | Count | Meaning |
|---|---:|---|
| `APPROVED_FOR_INTENDED_USE` | 5 | Public-domain official records cleared for automated research and future commercial use (subject to fair-access limits). |
| `RESEARCH_ONLY` | 2 | Preserved locally for retrospective research continuity only; NOT cleared for commercial redistribution or production trading. |
| `UNVERIFIED` | 1 | Upstream license or provenance unverified; excluded from production eligibility and primary signals. |
| `BLOCKED` | 1 | Explicitly prohibited by license or project governance; never accessed. |

## Detailed Dataset Audit

### 1. EDGAR XBRL Company Facts API (companyfacts JSON)
- **Classification:** `APPROVED_FOR_INTENDED_USE`
- **Provider:** U.S. Securities and Exchange Commission (SEC)
- **Source URL:** https://data.sec.gov/api/xbrl/companyfacts/
- **Access method:** HTTPS REST GET with descriptive User-Agent header
- **Automated access permission:** Permitted under SEC fair-access policy
- **Applicable request limits:** Maximum 10 requests/second; descriptive User-Agent required
- **Local storage permission:** Permitted (public-domain federal government records)
- **Redistribution restrictions:** Permitted (public domain; raw caches kept out of git for size hygiene)
- **Commercial-use permission:** Permitted (public domain, 17 U.S.C. § 105)
- **Attribution requirements:** Cite U.S. SEC EDGAR filings and accession numbers
- **Date checked:** 2026-12-21
- **Unresolved limitations:** Historical companyfacts reflects XBRL tags as filed; amended filings require accession-level timestamp discipline; pre-2011 coverage sparse for some tags

### 2. EDGAR Submissions API (filing history & acceptance timestamps)
- **Classification:** `APPROVED_FOR_INTENDED_USE`
- **Provider:** U.S. Securities and Exchange Commission (SEC)
- **Source URL:** https://data.sec.gov/submissions/
- **Access method:** HTTPS REST GET (primary CIK JSON + historical paginated archive JSONs)
- **Automated access permission:** Permitted under SEC fair-access policy
- **Applicable request limits:** Maximum 10 requests/second; descriptive User-Agent required
- **Local storage permission:** Permitted (public-domain federal government records)
- **Redistribution restrictions:** Permitted (raw caches kept out of git)
- **Commercial-use permission:** Permitted (public domain, 17 U.S.C. § 105)
- **Attribution requirements:** Cite U.S. SEC EDGAR
- **Date checked:** 2026-12-21
- **Unresolved limitations:** Older filings may occasionally lack acceptanceDateTime and require conservative filing-date end-of-day fallback

### 3. SEC Financial Statement Data Sets (DERA FSDS quarterly ZIPs)
- **Classification:** `APPROVED_FOR_INTENDED_USE`
- **Provider:** U.S. Securities and Exchange Commission (SEC)
- **Source URL:** https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets
- **Access method:** Official bulk ZIP download (not required as primary when companyfacts provides full U0 issuer history)
- **Automated access permission:** Permitted under SEC fair-access policy
- **Applicable request limits:** Maximum 10 requests/second; descriptive User-Agent required
- **Local storage permission:** Permitted
- **Redistribution restrictions:** Permitted (public domain)
- **Commercial-use permission:** Permitted
- **Attribution requirements:** Cite U.S. SEC DERA Financial Statement Data Sets
- **Date checked:** 2026-12-21
- **Unresolved limitations:** Quarterly release lag; issuer-specific companyfacts + submissions chosen for targeted 121-issuer U0 coverage without downloading multi-GB unrelated filings

### 4. Form 4 Insider Transactions & Form 8-K Item 2.02 local caches
- **Classification:** `APPROVED_FOR_INTENDED_USE`
- **Provider:** U.S. Securities and Exchange Commission (SEC)
- **Source URL:** https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/
- **Access method:** Read-only local cache from Event Alpha V4/V5 (`outputs/event_alpha_v5/`)
- **Automated access permission:** Permitted under SEC fair-access policy
- **Applicable request limits:** Maximum 10 requests/second (offline read-only in V10)
- **Local storage permission:** Permitted (excluded from git)
- **Redistribution restrictions:** Permitted (public domain)
- **Commercial-use permission:** Permitted
- **Attribution requirements:** Cite U.S. SEC EDGAR Form 4 / Form 8-K data sets
- **Date checked:** 2026-12-21
- **Unresolved limitations:** Existing Form 4 ZIP cache runs through 2026q1; no filings fabricated beyond cached coverage

### 5. Daily Treasury Bill Rates (coupon-equivalent 3-month/4-week proxy)
- **Classification:** `APPROVED_FOR_INTENDED_USE`
- **Provider:** U.S. Department of the Treasury
- **Source URL:** https://home.treasury.gov/resource-center/data-chart-center/interest-rates/
- **Access method:** Read-only local cache (`outputs/event_v71/rates/`)
- **Automated access permission:** Permitted (public U.S. government data)
- **Applicable request limits:** Reasonable fair use (offline read-only in V10)
- **Local storage permission:** Permitted
- **Redistribution restrictions:** Permitted (public domain)
- **Commercial-use permission:** Permitted
- **Attribution requirements:** Cite U.S. Department of the Treasury
- **Date checked:** 2026-12-21
- **Unresolved limitations:** Used as conservative T-bill benchmark and cash-yield proxy minus 50 bps annual haircut with zero floor

### 6. Historical equity & ETF OHLCV (`outputs/event_alpha/ohlcv_2016_2026.parquet`, `outputs/event_v7/etf_ohlcv.parquet`, `outputs/event_alpha_v5/ohlcv_sp500_2016_2026.parquet`)
- **Classification:** `RESEARCH_ONLY`
- **Provider:** Yahoo Finance (via `yfinance` cached exports)
- **Source URL:** https://finance.yahoo.com/
- **Access method:** Read-only existing local parquet caches (no new scraping in V10)
- **Automated access permission:** Restricted by Yahoo Terms of Service for commercial/automated use
- **Applicable request limits:** Not applicable (offline cached read-only); production requires licensed vendor feed
- **Local storage permission:** Preserved locally for non-commercial research continuity (excluded from git)
- **Redistribution restrictions:** Prohibited
- **Commercial-use permission:** Not cleared — requires replacement with licensed market data vendor (e.g., Polygon/CSI/Sharadar/Nasdaq Data Link) before production
- **Attribution requirements:** Yahoo Finance (research cache only)
- **Date checked:** 2026-12-21
- **Unresolved limitations:** Missing delisted securities, survivorship bias, split/dividend adjustment conventions unverified against primary exchange tape; NOT approved for commercial deployment

### 7. List of S&P 500 companies & historical constituent changes (`outputs/event_v8/data/wikipedia_sp500_changes.csv`, `outputs/event_alpha_v5/universe_sp500.csv`)
- **Classification:** `RESEARCH_ONLY`
- **Provider:** Wikipedia contributors
- **Source URL:** https://en.wikipedia.org/wiki/List_of_S%26P_500_companies
- **Access method:** Read-only existing local cache
- **Automated access permission:** Permitted via Wikimedia guidelines with User-Agent (offline read-only in V10)
- **Applicable request limits:** Offline read-only
- **Local storage permission:** Permitted under CC BY-SA 4.0 (excluded from git)
- **Redistribution restrictions:** Permitted under CC BY-SA 4.0 with share-alike and attribution
- **Commercial-use permission:** Permitted under CC BY-SA 4.0 for text/table structure, but NOT authoritative S&P DJI index data
- **Attribution requirements:** Wikipedia contributors, CC BY-SA 4.0
- **Date checked:** 2026-12-21
- **Unresolved limitations:** Crowdsourced history may omit announcement dates, share-class transitions, or older removals; lacks delisting returns and prices

### 8. Historical S&P 500 components CSV (`outputs/event_v8/data/S%26P%20500%20Historical%20Components%20`)
- **Classification:** `UNVERIFIED`
- **Provider:** Third-party GitHub/community archive (unverified provenance)
- **Source URL:** local cache only (upstream license unverified)
- **Access method:** Read-only inspection only; NOT used for trading signals
- **Automated access permission:** Not queried
- **Applicable request limits:** Not applicable
- **Local storage permission:** Preserved read-only in gitignored cache
- **Redistribution restrictions:** Not cleared
- **Commercial-use permission:** Not cleared — S&P Dow Jones Indices constituent history is proprietary
- **Attribution requirements:** Unverified
- **Date checked:** 2026-12-21
- **Unresolved limitations:** Upstream license, compilation methodology, and delisting completeness cannot be independently verified

### 9. CRSP / Compustat / IBES / TAQ institutional databases
- **Classification:** `BLOCKED`
- **Provider:** Wharton Research Data Services (WRDS) via MSU Academic License
- **Source URL:** https://wrds-www.wharton.upenn.edu/
- **Access method:** EXCLUDED — NOT ACCESSED
- **Automated access permission:** PROHIBITED by university license terms
- **Applicable request limits:** Strictly blocked from this project
- **Local storage permission:** PROHIBITED
- **Redistribution restrictions:** PROHIBITED
- **Commercial-use permission:** PROHIBITED under academic license
- **Attribution requirements:** N/A
- **Date checked:** 2026-12-21
- **Unresolved limitations:** Explicitly excluded by project governance; zero connections, packages, credentials, or datasets used

## Production Eligibility Separation

- **Cleared inputs for fundamental alpha research & potential future commercial rebuild:** SEC EDGAR (`companyfacts`, `submissions`, Form 4, Form 8-K) and U.S. Treasury rates.
- **Research-only inputs requiring replacement prior to any live/commercial use:** Yahoo Finance / `yfinance` OHLCV caches and Wikipedia S&P 500 constituent tables.
- **Never used:** WRDS / CRSP / Compustat / MSU academic databases and unverified third-party constituent archives.
