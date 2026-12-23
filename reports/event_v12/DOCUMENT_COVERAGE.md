# Event Alpha V12 — SEC Document Discovery & Coverage

- Manifest sample size (seed=42, stratified 2016–2026, U0): `120` filings across `15` issuers.
- Attempted / fetched or cached: `120` (`cache_hits = 120`).
- Verified `EX-99.1` exhibits (single verified + multi-resolved): `86` (`VERIFIED_EX99_1=86`, `AMBIGUOUS_EXHIBITS=0`).
- Rate-limit paused: `False`

## Exhibit Verification Status Breakdown

| Status | Count |
|---|---:|
| `NO_VERIFIED_EXHIBIT` | `34` |
| `VERIFIED_EX99_1` | `86` |

## Pilot Stratification by Era

| Era | Filings | Issuers |
|---|---:|---:|
| `2016_2018` | `30` | `15` |
| `2019_2021` | `30` | `15` |
| `2022_2024` | `30` | `15` |
| `2025_2026` | `30` | `15` |

## Licensing & Restrictions

- Official SEC EDGAR filing index (`{acc}-index.htm`) Document Type verification used (`EX-99.1`).
- Raw HTML exhibits cached locally under gitignored `outputs/event_v12/sec_cache/` only.
