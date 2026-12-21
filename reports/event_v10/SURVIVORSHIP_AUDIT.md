# Event Alpha V10 — Survivorship & Historical Universe Audit

**Full Historical Point-in-Time Universe (`U2`) Status:** `DATA_BLOCKED`

## Universe Classifications

- **U0 (`SURVIVOR_UNIVERSE`):** 121 names (3 with sparse OHLCV coverage: `AVB`, `EQR`, `EA`). Balanced 11-sector x 11-name liquid survivor list; contains survivorship and hindsight-selection bias.
- **U1 (`PARTIAL_POINT_IN_TIME`):** 121 U0 names filtered by documented addition date (118 have `date_added`). **U1 is NOT an unbiased point-in-time universe.**
- **U2 (`DATA_BLOCKED`):** 230 former S&P 500 removals documented from cached Wikipedia changes (`2016–2026`); 106 matched to CIK, 0 have verified delisting proceeds, and 230 lack delisting proceeds and historical prices. Zero delisting returns are NEVER fabricated.

## Annual Coverage Summary

```
 year  u0_total  u0_sparse_ohlcv  u1_eligible_midyear  u1_excluded_pre_addition  u0_missing_cik  u0_missing_date_added  removed_sp500_in_year  removed_unresolved_cik  removed_missing_delisting_proceeds
 2016       121                3                  109                        12               0                      3                     29                      19                                  29
 2017       121                3                  113                         8               0                      3                     27                      17                                  27
 2018       121                3                  114                         7               0                      3                     23                      18                                  23
 2019       121                3                  116                         5               0                      3                     24                      12                                  24
 2020       121                3                  117                         4               0                      3                     17                       9                                  17
 2021       121                3                  118                         3               0                      3                     19                      10                                  19
 2022       121                3                  118                         3               0                      3                     20                      14                                  20
 2023       121                3                  118                         3               0                      3                     15                       6                                  15
 2024       121                3                  118                         3               0                      3                     16                       5                                  16
 2025       121                3                  118                         3               0                      3                     19                       7                                  19
 2026       121                3                  118                         3               0                      3                     21                       7                                  21
```

## Methodological Safeguards

- Removed companies are NOT assumed to stop trading on their S&P 500 index-removal date.
- Delisting proceeds remain `NaN` where authoritative vendor/filing proceeds are absent.
- Future index additions are never applied prior to `membership_effective_from` and `membership_known_at`.
- All `U0` and `U1` results are explicitly labeled retrospective sensitivity research.
