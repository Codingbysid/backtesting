# S11 — Revenue & Operating-Margin Acceleration

- Status: `AVAILABLE`
- Primary events generated (top 20% with cooldown): `404`
- Total causal cross-section filing observations: `1396` (`42` unique issuers)
- Excluded (minimum peers `< 10`): `2151`
- Excluded (missing required fundamental inputs): `1628`
- Excluded (liquidity/stale/off-calendar): `151`

## Event Study Across Horizons (Top 20%, Net of 30 bps RT)
```
sleeve status  horizon  is_primary subset  n_obs  unique_issuers  gross_mean_bps  net_mean_bps  net_median_bps  net_clustered_se_bps  net_t_clustered  win_rate_pct  vs_spy_bps  vs_spy_t_clustered  vs_sector_bps      p05_bps     p95_bps  neg_spy_net_bps  positive_years  total_years
   S11     OK        5       False  top20    411              42       55.808226     25.808226       22.523732             19.330428         1.335109     52.068127   21.231297            1.340935      -3.101141  -531.122255  591.202553       -85.373698               5           11
   S11     OK       10       False  top20    411              42       94.835744     64.835744       50.314904             21.833407         2.969566     55.474453   44.120877            2.100308      -2.250692  -714.431224  875.231753       -78.732295               8           11
   S11     OK       20       False  top20    409              42       95.251294     65.251294       93.741992             30.575850         2.134080     55.501222   -2.982642           -0.102961     -24.067942 -1123.473617 1167.353820      -335.263106               8           11
   S11     OK       40        True  top20    402              42      197.226743    167.226743      156.799007             57.835845         2.891403     58.955224   17.477334            0.300760      12.216116 -1506.401696 1788.941197      -357.470925              10           11
   S11     OK       60       False  top20    400              42      310.555280    280.555280      229.319012             75.225040         3.729546     58.000000  -32.601828           -0.475021       7.156195 -1594.962914 1906.537601      -399.157017               9           11
```

## Score Quintile Spreads
```
sleeve  horizon  is_primary    quintile  n_obs  gross_mean_bps  net_mean_bps  vs_spy_bps  vs_sector_bps  win_rate_pct monotonic
   S11        5       False          Q1    276       17.874839    -12.125161    7.434041      20.511807     44.927536       NaN
   S11        5       False          Q2    262       46.278364     16.278364   -6.338574     -10.804708     52.671756       NaN
   S11        5       False          Q3    263       30.645841      0.645841   14.749855      16.330335     47.528517       NaN
   S11        5       False          Q4    257       53.581055     23.581055   26.886087      13.823723     54.085603       NaN
   S11        5       False          Q5    334       46.171567     16.171567   17.133422      -4.376429     52.095808       NaN
   S11        5       False Q5_minus_Q1   1392       28.296728     28.296728   28.296728     -24.888235           NaN     False
   S11       10       False          Q1    276      123.416207     93.416207   67.350443      63.891830     50.000000       NaN
   S11       10       False          Q2    261       59.503471     29.503471  -43.603544     -27.054920     53.256705       NaN
   S11       10       False          Q3    262       67.212449     37.212449   10.130239      17.697832     52.290076       NaN
   S11       10       False          Q4    257       85.197828     55.197828   49.150693       8.940812     57.587549       NaN
   S11       10       False          Q5    334       82.121212     52.121212   39.256101      -2.774266     54.191617       NaN
   S11       10       False Q5_minus_Q1   1390      -41.294996    -41.294996  -41.294996     -66.666096           NaN     False
   S11       20       False          Q1    276      163.665899    133.665899   60.916324      55.294876     53.623188       NaN
   S11       20       False          Q2    261      145.841962    115.841962  -13.085245     -19.574707     56.704981       NaN
   S11       20       False          Q3    262       94.590990     64.590990  -14.455975      12.044856     55.725191       NaN
   S11       20       False          Q4    257       85.500616     55.500616   24.194084       7.401130     56.809339       NaN
   S11       20       False          Q5    332       80.090779     50.090779   -6.446227     -26.514797     53.313253       NaN
   S11       20       False Q5_minus_Q1   1388      -83.575120    -83.575120  -83.575120     -81.809674           NaN     False
   S11       40        True          Q1    273      192.987489    162.987489   26.180940      75.108612     50.915751       NaN
   S11       40        True          Q2    255      103.998948     73.998948 -120.684217     -94.444912     55.294118       NaN
   S11       40        True          Q3    259      189.917888    159.917888  -27.557540      -2.718743     57.528958       NaN
   S11       40        True          Q4    253      120.737575     90.737575  -50.457288      -5.979459     53.754941       NaN
   S11       40        True          Q5    327      201.694019    171.694019   38.604494      14.129981     60.550459       NaN
   S11       40        True Q5_minus_Q1   1367        8.706530      8.706530    8.706530     -60.978631           NaN     False
   S11       60       False          Q1    272      331.977977    301.977977   -5.644148      89.055010     58.823529       NaN
   S11       60       False          Q2    254      255.100982    225.100982 -176.958052    -139.743033     58.267717       NaN
   S11       60       False          Q3    259      345.645699    315.645699   -0.532621      60.376828     61.003861       NaN
   S11       60       False          Q4    253      298.607613    268.607613  -25.198577      29.045918     55.731225       NaN
   S11       60       False          Q5    325      334.353103    304.353103   14.066512      38.043646     58.461538       NaN
   S11       60       False Q5_minus_Q1   1363        2.375126      2.375126    2.375126     -51.011364           NaN     False
```

## Rank Information Coefficient (Spearman)
```
sleeve  horizon  is_primary  n_obs  rank_ic_net  rank_ic_sector_adj  mean_annual_ic  positive_ic_years  total_ic_years
   S11        5       False   1392     0.031446            0.013296        0.035960                  7              11
   S11       10       False   1390     0.017499           -0.000475        0.024242                  6              11
   S11       20       False   1388    -0.023078           -0.008938       -0.005795                  5              11
   S11       40        True   1367     0.022649            0.008384        0.031498                  8              11
   S11       60       False   1363     0.014034            0.006067        0.014321                  6              11
```

## Matched Random Controls (500 draws: industry, decision session, lagged ADV half, horizon, 30 bps RT)
- Result: `{'status': 'OK', 'draws': 500, 'n_matched_events': 402, 'horizon': 40, 'observed_mean_bps': 167.23, 'control_median_bps': 183.67, 'control_mean_bps': 185.0, 'control_p95_bps': 248.63, 'excess_vs_control_bps': -17.78, 'p_value': 0.676}`
