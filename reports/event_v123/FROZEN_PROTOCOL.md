# Event Alpha V12.3 — Frozen Feasibility and Repair Protocol

Frozen on 2026-12-24 after the extraction-ceiling diagnostic and before any V12.3 parser result was evaluated.

## Base

- Base branch: `research/event-alpha-v12-2-parser-repair`
- Base commit: `db348b4451f9781c49e9bc7a9a29ba6725a2c83a`
- Working branch: `research/event-alpha-v12-3-guidance-feasibility`
- Parser version: `12.3.0`
- Seed: `1212026`
- V1–V12.2 source, reports, caches, and human labels are not modified.

## Source set

- Manifest: `outputs/event_v12/document_manifest.parquet`
- Documents: 120
- Verified EX-99.1 exhibits: 86
- Manifest fingerprint is recomputed at score time from CIK, accession, document hash, acceptance timestamp, and partition. A static hash constant is not treated as verification.
- No additional SEC documents are downloaded.

## Issuer split

The V12.1/V12.2 split is unchanged. Development issuers remain the only documents used to design repairs. The held-out issuers are previously observed validation data. Their aggregate diagnostics may be reported. Their document examples are not used to design fixes.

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

## Ceiling diagnostic, not ground truth

Before parser repair, regex discovery over the 86 cached exhibits found:

- 66 documents with a document-level annual prospective numeric revenue or EPS flag.
- 37 exhibits with a local potential annual revenue region.
- 28 exhibits with a local potential annual EPS region.
- 263 local potential regions.

These counts are optimistic regex coverage. They are not human-confirmed guidance. Issuer-year repeat counts that use every year mentioned in a filing are upper diagnostics and will be recomputed with stricter association.

## Fiscal evidence rules

A 10-K fiscal-year label is not assigned to every comparative fact. Annual evidence requires a verified filing reporting endpoint and an annual-duration fact matching that endpoint. Quarterly, year-to-date, and instantaneous facts are excluded. The unrestricted 10-K fallback is removed. Future filings are excluded. A single historical endpoint is insufficient. Variable-week issuers require an explicit forecast endpoint. December 31 is not assumed.

## Currency rules

Currency evidence is scoped to the local span, table denomination, guidance section, or an explicit filing-wide reporting-currency declaration. The first 500 characters of a filing are not currency evidence. A dollar sign alone is not USD when the context is silent or conflicting. Currencies are not converted.

## Metric association rules

Metric anchors are located before numeric spans. A range containing the word "and" is not split into separate metrics. Shared verbs and shared annual periods may apply to later metrics in the same sentence. Unrelated paragraphs do not supply numbers. Ambiguous associations are rejected.

## Deduplication rules

Complete forecasts may merge only on a full economic key including canonical numeric bounds. Incomplete records deduplicate only on identical source identity. Missing numbers do not create duplicates or conflicts. Conflicting complete ranges are quarantined.

## Revision history rules

States are EMPTY, ACTIVE, BLOCKED, and WITHDRAWN. An ambiguous material update blocks the baseline. A later accepted forecast after a block or withdrawal establishes a fresh baseline and does not create a revision across the gap. Equal acceptance timestamps are grouped and do not create chronology from accession order. S15 requires the same issuer, accession, period end, and reporting scope.

## Validation gates

- Independent human reviews: at least 60.
- Accepted validation predictions reviewed: at least 60.
- Precision: at least 0.95.
- Complete-record accuracy: at least 0.90.

Integrity is derived from manifest, cache, hash, parser-version, and prediction checks. Diagnostic review labels do not count toward validation. Precision and accuracy remain UNMEASURED without qualifying independent labels.

## Feasibility decision criteria

Engineering triage uses integrity, invariants, accepted totals, accepted validation predictions, observed repeat opportunities, comparable revisions, and unresolved material examples. Financial performance is not calculated. If the pilot remains inconclusive, another unrestricted parser rewrite is not the default next step.

S13, S14, and S15 remain unchanged.
