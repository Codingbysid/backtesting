# Event Alpha V10.1 — Corrected Matched Controls & S12 Stability Decision

**Verdict:** `REJECT` (statistical diagnostic correction only — no portfolio change)

## V10 Original vs V10.1 Corrected Matched Controls
```
sleeve  horizon  v10_orig_excess_bps  v10_orig_p_value  v101_mean_excess_bps  control_tail_fraction  clu_ci_low_bps  clu_ci_high_bps  blk_ci_low_bps  blk_ci_high_bps  avg_pool_size  missing_control_cells
   S10       60                -3.49             0.544                  5.62                 0.4331          -81.71            92.96          -70.94            88.75           4.96                      0
   S11       40               -17.78             0.676                 -8.07                 0.5768         -113.21            97.07          -86.70            72.67           4.91                      0
   S12       40                22.25             0.296                 21.33                 0.3154          -97.86           140.51          -83.25           118.12           5.00                      0
```

## S12 Concentration & Leave-One-Issuer-Out Stability (40d Horizon)
- Pooled net Rank IC: `0.0778` | Calendar-quarter cohort mean IC: `0.0698` (`n=42` quarters)
- Pooled sector-adj Rank IC: `0.0388` | Cohort mean sector-adj IC: `0.0200`
- Unique issuers: `32` | Effective issuer count (`1/HHI`): `21.17` | Top-5 share: `31.0%`
- Leave-one-issuer-out Rank IC range: `[0.0645, 0.0957]` (median `0.0779`; most influential excluded issuer: `WMT`)

Note: `control_tail_fraction` is a diagnostic only (not a dependence-adjusted p-value). Use issuer-clustered and calendar-block CIs.
