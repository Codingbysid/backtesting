# Phase 2 & 3 — Predeclared Holding Period Challengers & Signal Quality Tests

> **Exploratory Notice**: Challengers B–H were formulated after inspecting the V2 event study on the 2024–2026 history, so their full-sample metrics are exploratory rather than untouched out-of-sample evidence.

## 1. Phase 2 Predeclared Challengers (A–H)

All challengers preserve the exact production warmup (`10` sessions), buoy staleness limit (`<= 3` days), missing-news gate, and friction priority (`buoy >= 1.5 & news >= 1.5`, hold 5).

```
             name sharpe_gross sharpe_net cagr_pct max_dd_pct entries_per_week expectancy_bps avg_holding_sessions sharpe_1_5x positive_folds passes_all_targets
     A_production        1.628      1.373   11.704    -10.808            0.124        176.922                5.263       1.241          1.000              0.000
    B_moderate_h5        1.407      1.146   12.715    -11.760            0.169        141.471                5.577       1.013          0.750              0.000
C_intermediate_h5        1.325      1.106   11.427    -11.760            0.130        166.132                5.750       0.994          0.750              0.000
    D_moderate_h3        1.659      1.342   13.138     -8.081            0.182        134.217                3.821       1.180          0.750              0.000
      E_strong_h7        1.320      1.134   12.039    -11.784            0.111        206.619                7.353       1.039          1.000              0.000
   F_extended_h10        1.252      1.082   11.074    -13.439            0.098        212.912               10.000       0.994          0.750              0.000
  G_adaptive_hold        1.486      1.239   14.580     -9.229            0.169        161.008                5.385       1.113          1.000              0.000
  H_adaptive_conv        1.493      1.263   12.961     -9.229            0.169        143.687                5.385       1.146          1.000              0.000
```

## 2. Phase 3 Signal Quality Conditional Event Studies

Each feature is computed strictly causally up to close `t` and split into High vs Low halves using an expanding prior-day median (`shift(1).expanding(min_periods=20).median()`). Acceptance requires `|spread| >= 50 bps` and two-sided permutation `p < 0.10` consistently without sign flips.

```
                feature news_thresh horizon n_total n_high  n_low mean_net_high_pct mean_net_low_pct spread_bps spearman_rho perm_p_value        verdict
    prior_fro_vs_uso_5d       1.500   3.000  33.000 18.000 15.000             1.226            0.530     69.640        0.273        0.386         REJECT
 prior_sector_vs_uso_5d       1.500   3.000  33.000 20.000 13.000             1.136            0.561     57.494        0.284        0.504         REJECT
             news_accel       1.500   3.000  33.000 26.000  7.000             0.666            1.814   -114.837       -0.014        0.265         REJECT
          news_buoy_gap       1.500   3.000  33.000 31.000  2.000             1.025           -0.884    190.949       -0.010                      REJECT
trailing_spread_vol_20d       1.500   3.000  33.000 21.000 12.000             0.820            1.066    -24.560        0.120        0.777         REJECT
                  ovx_z       1.500   3.000  33.000 17.000 16.000             1.764            0.002    176.209        0.353        0.021 KEEP_CANDIDATE
 spread_valuation_z_60d       1.500   3.000  32.000 25.000  7.000             0.845            1.405    -55.996        0.134        0.584         REJECT
    prior_fro_vs_uso_5d       1.500   5.000  29.000 15.000 14.000             1.799            0.702    109.681        0.065        0.313         REJECT
 prior_sector_vs_uso_5d       1.500   5.000  29.000 17.000 12.000             1.726            0.623    110.296        0.124        0.380         REJECT
             news_accel       1.500   5.000  29.000 22.000  7.000             1.691           -0.056    174.679        0.295        0.177         REJECT
          news_buoy_gap       1.500   5.000  29.000 27.000  2.000             1.237            1.710    -47.396        0.122                      REJECT
trailing_spread_vol_20d       1.500   5.000  29.000 18.000 11.000             1.261            1.282     -2.048        0.114        0.990         REJECT
                  ovx_z       1.500   5.000  29.000 14.000 15.000             2.223            0.379    184.308        0.247        0.111         REJECT
 spread_valuation_z_60d       1.500   5.000  28.000 21.000  7.000             1.097            1.914    -81.697       -0.004        0.567         REJECT
    prior_fro_vs_uso_5d       2.000   3.000  21.000 12.000  9.000             1.705            0.053    165.191        0.504        0.115         REJECT
 prior_sector_vs_uso_5d       2.000   3.000  21.000 14.000  7.000             1.508           -0.025    153.280        0.503        0.158         REJECT
             news_accel       2.000   3.000  21.000 19.000  2.000             0.746            3.381   -263.450        0.214                      REJECT
          news_buoy_gap       2.000   3.000  21.000 19.000  2.000             1.195           -0.884    207.901       -0.123                      REJECT
trailing_spread_vol_20d       2.000   3.000  21.000 12.000  9.000             0.641            1.472    -83.123        0.048        0.438         REJECT
                  ovx_z       2.000   3.000  21.000 12.000  9.000             1.597            0.197    140.052        0.444        0.208         REJECT
 spread_valuation_z_60d       2.000   3.000  20.000 15.000  5.000             1.170            0.863     30.712        0.350        0.805         REJECT
    prior_fro_vs_uso_5d       2.000   5.000  19.000 11.000  8.000             2.010            1.240     77.001        0.214        0.563         REJECT
 prior_sector_vs_uso_5d       2.000   5.000  19.000 13.000  6.000             1.882            1.261     62.091        0.258        0.687         REJECT
             news_accel       2.000   5.000  19.000 18.000  1.000             1.766            0.245    152.158        0.368                      REJECT
          news_buoy_gap       2.000   5.000  19.000 17.000  2.000             1.683            1.710     -2.732       -0.142                      REJECT
trailing_spread_vol_20d       2.000   5.000  19.000 10.000  9.000             1.469            1.927    -45.834        0.191        0.775         REJECT
                  ovx_z       2.000   5.000  19.000 10.000  9.000             2.702            0.557    214.567        0.491        0.095 KEEP_CANDIDATE
 spread_valuation_z_60d       2.000   5.000  18.000 13.000  5.000             1.409            2.671   -126.174       -0.051        0.433         REJECT
```
