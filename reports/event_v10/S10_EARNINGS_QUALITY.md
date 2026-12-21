# S10 — Earnings Quality & Accruals

- Status: `AVAILABLE`
- Primary events generated (top 20% with cooldown): `835`
- Total causal cross-section filing observations: `3809` (`98` unique issuers)
- Excluded (minimum peers `< 10`): `405`
- Excluded (missing required fundamental inputs): `74`
- Excluded (liquidity/stale/off-calendar): `60`

## Event Study Across Horizons (Top 20%, Net of 30 bps RT)
```
sleeve status  horizon  is_primary subset  n_obs  unique_issuers  gross_mean_bps  net_mean_bps  net_median_bps  net_clustered_se_bps  net_t_clustered  win_rate_pct  vs_spy_bps  vs_spy_t_clustered  vs_sector_bps      p05_bps     p95_bps  neg_spy_net_bps  positive_years  total_years
   S10     OK        5       False  top20   1042              86       50.228414     20.228414       14.147076             13.891657         1.456156     51.535509   21.111280            1.572705      12.176547  -605.652160  666.252328      -132.726296               7           11
   S10     OK       10       False  top20   1042              86       76.039231     46.039231       33.383971             19.339546         2.380575     53.358925   21.935607            1.316328      11.247424  -834.494276 1001.120208      -157.830701               6           11
   S10     OK       20       False  top20   1040              86      133.065779    103.065779       82.983543             29.498454         3.493938     54.038462   25.774239            1.042847      27.858063 -1163.241605 1482.222626      -355.134511               9           11
   S10     OK       40       False  top20   1022              86      215.445134    185.445134      157.895448             33.349176         5.560711     56.947162   25.279485            0.814784      53.330659 -1552.374263 1959.084484      -476.209135               8           11
   S10     OK       60        True  top20   1019              86      364.346468    334.346468      224.032612             49.841600         6.708181     57.212954  -15.163850           -0.326631      51.393998 -1827.530201 2641.375681      -339.453668               9           11
```

## Score Quintile Spreads
```
sleeve  horizon  is_primary    quintile  n_obs  gross_mean_bps  net_mean_bps  vs_spy_bps  vs_sector_bps  win_rate_pct monotonic
   S10        5       False          Q1    696       35.912585      5.912585    6.623231       1.024555     51.436782       NaN
   S10        5       False          Q2    711       67.020203     37.020203   28.608361      19.023169     49.929677       NaN
   S10        5       False          Q3    701       38.514893      8.514893    7.108604       7.051837     49.786020       NaN
   S10        5       False          Q4    718       47.220551     17.220551   10.040597      14.671513     49.442897       NaN
   S10        5       False          Q5    974       46.465332     16.465332   18.982412       9.243835     51.129363       NaN
   S10        5       False Q5_minus_Q1   3800       10.552747     10.552747   10.552747       8.219280           NaN     False
   S10       10       False          Q1    696       79.689135     49.689135   29.125717      23.646140     55.172414       NaN
   S10       10       False          Q2    711      108.482899     78.482899   52.863387      36.303512     56.680731       NaN
   S10       10       False          Q3    700       62.089665     32.089665    7.733836      -7.270605     52.857143       NaN
   S10       10       False          Q4    716       49.880886     19.880886   -1.344510      12.071158     50.837989       NaN
   S10       10       False          Q5    974       71.427944     41.427944   20.886918       9.826160     53.285421       NaN
   S10       10       False Q5_minus_Q1   3797       -8.261191     -8.261191   -8.261191     -13.819980           NaN     False
   S10       20       False          Q1    696      118.596591     88.596591   12.086378       9.502661     54.022989       NaN
   S10       20       False          Q2    708      135.546599    105.546599   22.993334      30.702515     58.615819       NaN
   S10       20       False          Q3    699      146.596847    116.596847   34.362976      19.865026     55.937053       NaN
   S10       20       False          Q4    716      111.698351     81.698351   -4.159552      14.656666     54.469274       NaN
   S10       20       False          Q5    972      129.331047     99.331047   23.416235      25.422229     54.012346       NaN
   S10       20       False Q5_minus_Q1   3791       10.734456     10.734456   10.734456      15.919567           NaN     False
   S10       40       False          Q1    678      184.759928    154.759928  -18.175606      18.908820     53.982301       NaN
   S10       40       False          Q2    696      200.929392    170.929392  -23.550252       8.627866     56.178161       NaN
   S10       40       False          Q3    690      183.919612    153.919612  -24.298214      26.721632     55.797101       NaN
   S10       40       False          Q4    702      178.184545    148.184545  -38.303207      13.655480     55.128205       NaN
   S10       40       False          Q5    957      225.051067    195.051067   38.560324      68.292009     57.053292       NaN
   S10       40       False Q5_minus_Q1   3723       40.291139     40.291139   40.291139      49.383189           NaN     False
   S10       60        True          Q1    677      330.751026    300.751026  -25.443849      26.895235     57.902511       NaN
   S10       60        True          Q2    695      412.701141    382.701141   25.194240      82.968242     60.575540       NaN
   S10       60        True          Q3    690      343.598616    313.598616  -13.692446      70.786338     59.420290       NaN
   S10       60        True          Q4    702      340.766823    310.766823  -44.931660      16.384957     58.262108       NaN
   S10       60        True          Q5    954      386.939990    356.939990    8.767521      74.639542     57.861635       NaN
   S10       60        True Q5_minus_Q1   3718       56.188963     56.188963   56.188963      47.744307           NaN     False
```

## Rank Information Coefficient (Spearman)
```
sleeve  horizon  is_primary  n_obs  rank_ic_net  rank_ic_sector_adj  mean_annual_ic  positive_ic_years  total_ic_years
   S10        5       False   3800     0.012347            0.015724        0.008266                  7              11
   S10       10       False   3797    -0.023718           -0.011130       -0.026338                  4              11
   S10       20       False   3791     0.000537            0.004122       -0.008226                  5              11
   S10       40       False   3723     0.024671            0.024994        0.021419                  8              11
   S10       60        True   3718    -0.003613            0.003549        0.000516                  6              11
```

## Matched Random Controls (500 draws: industry, decision session, lagged ADV half, horizon, 30 bps RT)
- Result: `{'status': 'OK', 'draws': 500, 'n_matched_events': 1019, 'horizon': 60, 'observed_mean_bps': 334.35, 'control_median_bps': 336.81, 'control_mean_bps': 337.84, 'control_p95_bps': 388.38, 'excess_vs_control_bps': -3.49, 'p_value': 0.544}`
