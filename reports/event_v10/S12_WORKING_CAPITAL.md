# S12 — Working-Capital Efficiency

- Status: `AVAILABLE`
- Primary events generated (top 20% with cooldown): `189`
- Total causal cross-section filing observations: `694` (`32` unique issuers)
- Excluded (minimum peers `< 10`): `2223`
- Excluded (missing required fundamental inputs): `1371`
- Excluded (liquidity/stale/off-calendar): `60`

## Event Study Across Horizons (Top 20%, Net of 30 bps RT)
```
sleeve status  horizon  is_primary subset  n_obs  unique_issuers  gross_mean_bps  net_mean_bps  net_median_bps  net_clustered_se_bps  net_t_clustered  win_rate_pct  vs_spy_bps  vs_spy_t_clustered  vs_sector_bps      p05_bps     p95_bps  neg_spy_net_bps  positive_years  total_years
   S12     OK        5       False  top20    191              31       56.501214     26.501214       27.645826             20.532226         1.290713     53.403141   40.188932            1.898491      39.090204  -412.945561  498.164266        14.597051               7           11
   S12     OK       10       False  top20    190              30       85.330719     55.330719       13.586749             31.852137         1.737112     52.631579   57.849685            1.726169      54.730074  -599.718164  782.000680         9.189365               7           11
   S12     OK       20       False  top20    188              28      115.419829     85.419829      122.369729             47.732353         1.789558     56.382979   19.753151            0.457891      49.782402  -737.362850 1016.621575      -135.616439               8           11
   S12     OK       40        True  top20    183              27      227.407084    197.407084      223.522789             63.864760         3.091017     65.573770   11.251696            0.175543      69.535203 -1156.240519 1455.929802      -200.373106              10           11
   S12     OK       60       False  top20    183              27      339.249137    309.249137      314.954049             69.275421         4.464053     63.387978  -68.736827           -0.896249      99.536431 -1404.428795 1904.204963      -136.131610              10           11
```

## Score Quintile Spreads
```
sleeve  horizon  is_primary    quintile  n_obs  gross_mean_bps  net_mean_bps  vs_spy_bps  vs_sector_bps  win_rate_pct monotonic
   S12        5       False          Q1    131       -0.389825    -30.389825  -22.559687     -15.853871     42.748092       NaN
   S12        5       False          Q2    132       10.425447    -19.574553   -7.427535       2.882261     46.212121       NaN
   S12        5       False          Q3    134       43.107910     13.107910   24.285513      22.991905     50.000000       NaN
   S12        5       False          Q4    137       53.044130     23.044130   18.897936      25.169000     53.284672       NaN
   S12        5       False          Q5    158       48.588733     18.588733   33.976606      28.499360     52.531646       NaN
   S12        5       False Q5_minus_Q1    692       48.978558     48.978558   48.978558      44.353231           NaN     False
   S12       10       False          Q1    131      -12.653909    -42.653909  -27.148438     -18.059630     48.854962       NaN
   S12       10       False          Q2    131       39.651137      9.651137   -6.265909      16.392174     52.671756       NaN
   S12       10       False          Q3    134       98.276775     68.276775   50.557515      39.134596     55.970149       NaN
   S12       10       False          Q4    137       65.362174     35.362174   31.089373      17.857559     56.934307       NaN
   S12       10       False          Q5    157       72.262013     42.262013   35.549285      36.970325     50.955414       NaN
   S12       10       False Q5_minus_Q1    690       84.915922     84.915922   84.915922      55.029954           NaN     False
   S12       20       False          Q1    131       -5.484954    -35.484954  -84.111122     -32.037191     45.801527       NaN
   S12       20       False          Q2    130       49.616931     19.616931  -25.561777      12.016210     53.846154       NaN
   S12       20       False          Q3    134      146.043653    116.043653   62.982880      81.040502     58.955224       NaN
   S12       20       False          Q4    136      106.294171     76.294171   -8.598264      32.710969     53.676471       NaN
   S12       20       False          Q5    156       95.962839     65.962839   -6.953888      27.924006     53.846154       NaN
   S12       20       False Q5_minus_Q1    687      101.447793    101.447793  101.447793      59.961197           NaN     False
   S12       40        True          Q1    125       63.428115     33.428115 -180.296710     -33.606341     52.800000       NaN
   S12       40        True          Q2    127       89.076132     59.076132 -146.252938      -1.526348     51.181102       NaN
   S12       40        True          Q3    132      210.625732    180.625732   -1.096271     115.174119     56.818182       NaN
   S12       40        True          Q4    129      123.340864     93.340864  -82.776270      42.883911     59.689922       NaN
   S12       40        True          Q5    152      228.215795    198.215795   -6.343723      50.286527     65.131579       NaN
   S12       40        True Q5_minus_Q1    665      164.787680    164.787680  164.787680      83.892868           NaN     False
   S12       60       False          Q1    124      181.438765    151.438765 -247.535443     -27.379900     57.258065       NaN
   S12       60       False          Q2    125      211.479345    181.479345 -224.953014      20.269445     58.400000       NaN
   S12       60       False          Q3    131      280.390533    250.390533  -67.255738      95.614475     57.251908       NaN
   S12       60       False          Q4    129      251.571586    221.571586 -119.690115      54.445488     55.813953       NaN
   S12       60       False          Q5    152      353.389018    323.389018  -60.559930      98.275830     63.815789       NaN
   S12       60       False Q5_minus_Q1    661      171.950254    171.950254  171.950254     125.655730           NaN     False
```

## Rank Information Coefficient (Spearman)
```
sleeve  horizon  is_primary  n_obs  rank_ic_net  rank_ic_sector_adj  mean_annual_ic  positive_ic_years  total_ic_years
   S12        5       False    692     0.079580            0.078342        0.083739                  9              11
   S12       10       False    690     0.060445            0.059034        0.063942                  8              11
   S12       20       False    687     0.055488            0.029498        0.054181                  9              11
   S12       40        True    665     0.077798            0.038750        0.082853                  8              11
   S12       60       False    661     0.047040            0.025009        0.067092                  8              11
```

## Matched Random Controls (500 draws: industry, decision session, lagged ADV half, horizon, 30 bps RT)
- Result: `{'status': 'OK', 'draws': 500, 'n_matched_events': 183, 'horizon': 40, 'observed_mean_bps': 197.41, 'control_median_bps': 176.02, 'control_mean_bps': 175.16, 'control_p95_bps': 250.91, 'excess_vs_control_bps': 22.25, 'p_value': 0.296}`
