# Event Alpha Data Quality & Survivorship Audit (2016–2026)

## 1. Equity & ETF OHLCV (`yfinance`, Real Public Market Data)
- **Calendar:** `2016-01-04` -> `2026-12-14` (`2753` SPY-anchored trading sessions)
- **Universe Coverage:** `121/121` equities loaded; missing tickers: `[]`
- **Partial-History Equities (<99% bars):** `{'DOW': 0.7069, 'AVB': 0.0004, 'EQR': 0.0004, 'EA': 0.0004}`
- **Average Lagged Eligible Equities/Day:** `116.92` (`median ADV_20 >= $5M`, `price >= $5`)

## 2. SEC EDGAR Form 4 Open-Market Purchases
- **Source:** SEC EDGAR Quarterly Form 345 Datasets (`41` quarters loaded, missing/future: `['2026q2:404', '2026q3:404']`)
- **Filtered Open-Market Purchase Rows (`TRANS_CODE=='P'`, `A`):** `3773` rows across `112` universe issuers (`2456` unique filings)
- **Signal Date Span:** `2016-01-07` -> `2026-03-20`
- **Exact SEC `acceptanceDateTime` Enrichment:** `98.49%` of filings matched exact SEC UTC acceptance timestamps (pre-15:45 ET assigned same trading day; >=15:45 ET or un-timestamped shifted conservatively to next trading day).

## 3. Explicit Disclosures (Survivorship, Delisting & Examined Dates)
- **Survivorship & Delisting Bias:** Equity universe consists of 121 contemporary liquid US sector leaders downloaded via yfinance; delisted historical constituents are excluded and must be factored into bias assessment. Long-only alpha metrics on a surviving contemporary large-cap cohort carry upward survivorship bias relative to CRSP/Sharadar delisting-adjusted universes and must be discounted before live deployment.
- **Previously Examined Dates Disclosure:** Dates `2024-01-02` through `2026-12-14` for these 121 equities were previously loaded during CCFA V3 sector research; `2016-01-01` through `2023-12-31` and all SEC Form 4 insider purchase clusters were completely unexamined prior to Event Alpha.
