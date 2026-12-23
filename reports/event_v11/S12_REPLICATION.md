# Event Alpha V11 — S12 Replication Across Peer Universes (40d Horizon)

## V11_0 (U0 peers)
- Study obs: `694` | Unique issuers: `32` | Eff. issuers (`1/HHI`): `21.17`
- Pooled net Rank IC: `0.0778` | Cohort mean IC: `0.0698` (`n=42` qtrs)
- Pooled sector-adj IC: `0.0388` | LOO IC range: `[0.0645, 0.0957]`
- Corrected matched control (`500` draws): excess `+21.33 bps`, tail_frac `0.3154`, clu 95% CI `[-97.9, 140.5]`, blk 95% CI `[-83.2, 118.1]`
```
          sleeve status  horizon  is_primary subset  n_obs  unique_issuers  gross_mean_bps  net_mean_bps  net_median_bps  net_clustered_se_bps  net_t_clustered  win_rate_pct  vs_spy_bps  vs_spy_t_clustered  vs_sector_bps      p05_bps     p95_bps  neg_spy_net_bps  positive_years  total_years
V11_0 (U0 peers)     OK       40        True  top20    183              27      227.407084    197.407084      223.522789              63.86476         3.091017      65.57377   11.251696            0.175543      69.535203 -1156.240519 1455.929802      -200.373106              10           11
```
```
          sleeve  horizon  is_primary    quintile  n_obs  gross_mean_bps  net_mean_bps  vs_spy_bps  vs_sector_bps  win_rate_pct monotonic
V11_0 (U0 peers)       40        True          Q1    125       63.428115     33.428115 -180.296710     -33.606341     52.800000       NaN
V11_0 (U0 peers)       40        True          Q2    127       89.076132     59.076132 -146.252938      -1.526348     51.181102       NaN
V11_0 (U0 peers)       40        True          Q3    132      210.625732    180.625732   -1.096271     115.174119     56.818182       NaN
V11_0 (U0 peers)       40        True          Q4    129      123.340864     93.340864  -82.776270      42.883911     59.689922       NaN
V11_0 (U0 peers)       40        True          Q5    152      228.215795    198.215795   -6.343723      50.286527     65.131579       NaN
V11_0 (U0 peers)       40        True Q5_minus_Q1    665      164.787680    164.787680  164.787680      83.892868           NaN     False
```

## V11_1 (U3 peers)
- Study obs: `2541` | Unique issuers: `68` | Eff. issuers (`1/HHI`): `62.32`
- Pooled net Rank IC: `0.0062` | Cohort mean IC: `0.0019` (`n=43` qtrs)
- Pooled sector-adj IC: `-0.0298` | LOO IC range: `[0.0003, 0.0151]`
- Corrected matched control (`500` draws): excess `-41.86 bps`, tail_frac `0.9002`, clu 95% CI `[-106.3, 22.5]`, blk 95% CI `[-120.5, 40.7]`
```
          sleeve status  horizon  is_primary subset  n_obs  unique_issuers  gross_mean_bps  net_mean_bps  net_median_bps  net_clustered_se_bps  net_t_clustered  win_rate_pct  vs_spy_bps  vs_spy_t_clustered  vs_sector_bps      p05_bps     p95_bps  neg_spy_net_bps  positive_years  total_years
V11_1 (U3 peers)     OK       40        True  top20    565              66      221.122284    191.122284      140.065823             40.602611         4.707143     55.929204   13.375009            0.335206      14.308815 -1389.979962 2009.462059      -523.738841               8           11
```
```
          sleeve  horizon  is_primary    quintile  n_obs  gross_mean_bps  net_mean_bps  vs_spy_bps  vs_sector_bps  win_rate_pct monotonic
V11_1 (U3 peers)       40        True          Q1    391      173.185268    143.185268  -12.603570      59.581479     53.196931       NaN
V11_1 (U3 peers)       40        True          Q2    501      234.704078    204.704078   14.002209      84.835270     57.485030       NaN
V11_1 (U3 peers)       40        True          Q3    548      195.282254    165.282254  -18.588686      27.152264     58.211679       NaN
V11_1 (U3 peers)       40        True          Q4    514      188.840476    158.840476  -23.355096      27.470053     56.614786       NaN
V11_1 (U3 peers)       40        True          Q5    524      222.575885    192.575885   17.308125      24.050870     55.534351       NaN
V11_1 (U3 peers)       40        True Q5_minus_Q1   2478       49.390617     49.390617   49.390617     -35.530609           NaN     False
```
