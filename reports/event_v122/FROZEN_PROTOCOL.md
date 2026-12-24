# Event Alpha V12.2 — Frozen Extraction Repair Protocol

Frozen on 2026-12-24 after V12.1 baseline diagnostics and before any V12.2 parser result was evaluated.

## Base

- Base branch: `research/event-alpha-v12-1-extraction-validation`
- Base commit: `54a102b2b0193450972e47ca08b5ba79b4b39189`
- Working branch: `research/event-alpha-v12-2-parser-repair`
- Parser version: `12.2.0`
- Seed: `1212026`
- V1–V12.1 source, reports, SEC caches, and human labels are not modified.

## Frozen source set

- Manifest: `outputs/event_v12/document_manifest.parquet`
- Manifest SHA-256: `afb745221bf6e3e39dd151b2b24401c5ec74f623b5ac6baa3babd2d24f47f88c`
- Documents: 120
- Verified EX-99.1 exhibits: 86
- V12.1 frozen inventory SHA-256: `ccc9d057dd74061a1fe71575a78ceb0d8dcd944e390af9266c82f5a9c74594ef`
- V12.1 predictions: `outputs/event_v121/predictions.parquet`
- No additional SEC documents are downloaded in V12.2.

## Issuer split

The V12.1 split is unchanged. All documents from one issuer stay in one partition. Issuers are ordered by `stable_hash([1212026, cik])`. The first `round(n/3)` issuers are the held-out issuers.

| CIK | Partition |
|---|---|
| 0000021665 | development |
| 0000032604 | development |
| 0000050863 | development |
| 0000079879 | validation |
| 0000087347 | validation |
| 0000104169 | development |
| 0000354950 | development |
| 0000713676 | validation |
| 0000715957 | validation |
| 0000731766 | development |
| 0001053507 | development |
| 0001090012 | development |
| 0001091667 | development |
| 0001326801 | validation |
| 0001341439 | development |

Rule design uses development-partition documents only. The held-out issuers have already contributed aggregate V12.1 diagnostics, including candidate counts and confidence totals. They are previously observed validation data, not a fresh external sample. A future independent validation sample is required before any strong external-validity claim.

## Candidate admission rules

A numeric cell or sentence is not a guidance candidate merely because it contains a number and sits near the words revenue or EPS.

Admission requires all of the following:

1. The observation lies in a prospective guidance region.
2. The metric and the numeric value are associated in the same cell, range, or sentence.
3. Forward-looking evidence is explicit. Generic forward-looking-statement disclaimers are not guidance evidence.
4. Historical statements, actual-result columns, analyst consensus, and GAAP reconciliation tables are rejected unless a separate guidance column is structurally identified.
5. Numeric ranges are taken only from the eligible local observation. Surrounding context may supply units or fiscal periods only when structurally applicable.
6. Fiscal years, percentages, footnote markers, and page numbers are not absolute guidance values.
7. Withdrawals, reaffirmations, previous guidance, and unresolved roles are classified separately from accepted annual forecasts.
8. Expanded rowspan or colspan cells do not create duplicate predictions.

## Fiscal-calendar requirements

Fiscal endpoints are resolved only from evidence known at or before the filing acceptance timestamp:

1. Explicit forecast period-end date in the local guidance.
2. Explicit forecast period-end date in the applicable table heading.
3. Same-filing fiscal-year definition.
4. Earlier issuer-specific SEC filing evidence with at least two consecutive consistent annual endpoints.
5. Timestamp-verifiable V10 point-in-time period ends, subject to the same history and variability rules.

December 31 is not assumed. A single historical month/day is insufficient. Variable 52/53-week calendars are not inferred as fixed dates. Future filings are not used. Quarterly references are resolved before generic fiscal-year references. Quarterly forecasts are excluded from annual event eligibility.

An annual fiscal year may be labeled `ANNUAL_FY_IDENTIFIED_DATE_UNRESOLVED` when the year is known and the endpoint is not. Those records are not admitted to the annual event study.

## Validation thresholds

These thresholds are unchanged from V12.1:

- Independent human reviews: at least 60.
- Accepted validation predictions reviewed: at least 60.
- Precision: at least 0.95.
- Complete-record accuracy: at least 0.90.

Thresholds are not lowered. Rejected candidates are not a substitute validation population. If no accepted validation predictions exist, the review application is not launched as a substitute labeling exercise.

## Research boundaries

S13, S14, and S15 remain the frozen hypotheses. V12.2 does not change those definitions, load market data, calculate returns, optimize parameters, or run a portfolio. Outcome-based parser adjustments are prohibited. Synthetic tests establish functional behavior only.

## Baseline diagnostic, not accuracy

V12.1 produced 12,272 candidates from 81 documents that yielded at least one candidate. 11,200 of those candidates, 91.26%, originated in tables. 255 records were `RECONCILIATION_ONLY` and were outside the reported high-confidence and ambiguous totals. These counts describe the failed admission process. They are not measured precision or recall.
