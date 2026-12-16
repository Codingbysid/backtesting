# Phase 6 — Robustness, Cost Sensitivity, Outliers & Purged Expanding-Window Validation

> **Validation Scope Disclosure**: All 2024–2026 history analyzed here was previously observed during V1/V2 development. Expanding-window purged CV tests causal parameter stability within that history, not untouched future out-of-sample data.

Total trials charged in Deflated Sharpe Ratio (DSR) multiple-testing penalty: `N = 37`.

## 1. Full Candidate Robustness Matrix

```
                         name                 family sharpe_gross sharpe_net   cagr max_drawdown calmar entries_per_week independent_events_per_week annual_turnover expectancy_bps avg_holding_sessions pct_time_invested
                 A_production      phase2_challenger        1.628      1.373  0.117       -0.108  1.083            0.124                       0.124          13.281        176.922                5.263             0.135
                B_moderate_h5      phase2_challenger        1.407      1.146  0.127       -0.118  1.081            0.169                       0.169          18.049        141.471                5.577             0.196
            C_intermediate_h5      phase2_challenger        1.325      1.106  0.114       -0.118  0.972            0.130                       0.130          13.962        166.132                5.750             0.155
                D_moderate_h3      phase2_challenger        1.659      1.342  0.131       -0.081  1.626            0.182                       0.182          19.411        134.217                3.821             0.145
                  E_strong_h7      phase2_challenger        1.320      1.134  0.120       -0.118  1.022            0.111                       0.111          11.919        206.619                7.353             0.169
               F_extended_h10      phase2_challenger        1.252      1.082  0.111       -0.134  0.824            0.098                       0.098          10.557        212.912               10.000             0.203
              G_adaptive_hold      phase2_challenger        1.486      1.239  0.146       -0.092  1.580            0.169                       0.169          18.049        161.008                5.385             0.189
              H_adaptive_conv      phase2_challenger        1.493      1.263  0.130       -0.092  1.404            0.169                       0.169          14.218        143.687                5.385             0.189
 P4_CrudeBasket4_A_production phase4_universe_basket        1.627      1.333  0.103       -0.066  1.567            0.124                       0.130          13.555        155.972                5.263             0.135
   P4_AllTanker7_A_production phase4_universe_basket        1.388      1.087  0.084       -0.083  1.007            0.124                       0.130          13.543        128.547                5.263             0.135
P4_CrudeBasket4_B_moderate_h5 phase4_universe_basket        1.400      1.090  0.106       -0.094  1.128            0.170                       0.189          18.329        118.251                5.577             0.196
  P4_AllTanker7_B_moderate_h5 phase4_universe_basket        1.227      0.901  0.084       -0.090  0.936            0.170                       0.189          18.317         95.821                5.577             0.196
                   RV_FRO_DHT  phase5_relative_value        1.014      0.241  0.012       -0.116  0.106            0.144                       0.144          15.004         17.832                6.682             0.199
                   RV_FRO_TNK  phase5_relative_value        0.417      0.002 -0.003       -0.099 -0.028            0.111                       0.111          11.715         -0.075                9.059             0.208
                  RV_FRO_INSW  phase5_relative_value        1.467      1.006  0.070       -0.053  1.315            0.111                       0.111          11.681        119.175                7.059             0.162
                   RV_DHT_TNK  phase5_relative_value        0.025     -0.365 -0.034       -0.177 -0.192            0.104                       0.104          10.983        -60.625               10.188             0.221
                  RV_DHT_INSW  phase5_relative_value       -0.366     -0.707 -0.061       -0.255 -0.241            0.091                       0.091           9.584       -126.775               10.571             0.200
                  RV_TNK_INSW  phase5_relative_value       -0.747     -1.182 -0.086       -0.241 -0.358            0.111                       0.111          11.811       -150.618               10.765             0.248
                 RV_STNG_TRMD  phase5_relative_value        1.154      0.581  0.039       -0.097  0.400            0.130                       0.130          13.811         59.708                7.500             0.203
                  RV_STNG_ASC  phase5_relative_value        1.025      0.458  0.025       -0.056  0.442            0.111                       0.111          11.594         44.063                6.000             0.138
                  RV_TRMD_ASC  phase5_relative_value        1.175      0.730  0.065       -0.096  0.680            0.124                       0.124          13.007        103.652                7.105             0.183
                  RV_FRO_STNG  phase5_relative_value        0.841      0.438  0.035       -0.117  0.295            0.124                       0.124          13.041         57.919                8.263             0.212
     Combo_A_plus_RV_FRO_INSW phase7_portfolio_combo        2.097      1.602  0.170       -0.132  1.288            0.183                       0.183          23.402        169.912                6.679             0.253
```

## 2. Cost Stress, Bootstrap CIs, Outliers & Gate Flags

```
                         name sharpe_net sharpe_1_5x sharpe_2_0x sharpe_ci95_low sharpe_ci95_high deflated_sharpe positive_folds corr_with_production sharpe_ex_best1 sharpe_ex_best3 exp_ex1_bps exp_ex3_bps passes_all_targets
                 A_production      1.373       1.241       1.107           0.283            2.311           0.629          1.000                1.000           1.253           0.907     148.975     100.573              0.000
                B_moderate_h5      1.146       1.013       0.879          -0.014            2.284           0.437          0.750                0.753           0.949           0.604     117.517      72.355              0.000
            C_intermediate_h5      1.106       0.994       0.881          -0.047            2.184           0.413          0.750                0.806           0.895           0.521     135.911      76.973              0.000
                D_moderate_h3      1.342       1.180       1.015           0.409            2.206           0.641          0.750                0.661           1.054           0.815     102.064      65.013              0.000
                  E_strong_h7      1.134       1.039       0.943          -0.089            2.395           0.368          1.000                0.781           0.932           0.515     170.424      94.209              0.000
               F_extended_h10      1.082       0.994       0.906          -0.109            2.037           0.398          0.750                0.737           0.931           0.538     179.550     111.901              0.000
              G_adaptive_hold      1.239       1.113       0.985           0.095            2.382           0.458          1.000                0.693           1.056           0.688     136.019      86.635              0.000
              H_adaptive_conv      1.263       1.146       1.027           0.134            2.440           0.437          1.000                0.729           1.061           0.642     118.005      67.055              0.000
 P4_CrudeBasket4_A_production      1.333       1.180       1.025           0.370            2.222           0.621          1.000                0.936           1.216           0.857     126.861      84.221              0.000
   P4_AllTanker7_A_production      1.087       0.932       0.774           0.081            2.037           0.433          0.750                0.906           0.925           0.499      97.912      55.218              0.000
P4_CrudeBasket4_B_moderate_h5      1.090       0.931       0.770           0.045            2.189           0.405          1.000                0.726           0.936           0.544      95.781      56.473              0.000
  P4_AllTanker7_B_moderate_h5      0.901       0.735       0.567          -0.216            1.993           0.284          0.750                0.728           0.726           0.297      72.455      29.339              0.000
                   RV_FRO_DHT      0.241      -0.136      -0.495          -0.895            1.145           0.040          0.750                0.029           0.059          -0.202       3.849     -17.194              0.000
                   RV_FRO_TNK      0.002      -0.201      -0.400          -1.109            0.954           0.016          0.500                0.027          -0.380          -0.604     -48.501     -84.309              0.000
                  RV_FRO_INSW      1.006       0.776       0.549           0.045            1.997           0.337          1.000               -0.026           0.788           0.533      94.302      69.227              0.000
                   RV_DHT_TNK     -0.365      -0.554      -0.737          -1.464            0.643           0.003          0.250                0.039          -0.480          -0.663     -80.442    -120.790              0.000
                  RV_DHT_INSW     -0.707      -0.870      -1.027          -1.847            0.403           0.000          0.250               -0.041          -0.995          -1.199    -165.765    -231.007              0.000
                  RV_TNK_INSW     -1.182      -1.392      -1.596          -2.388            0.001           0.000          0.250               -0.035          -1.235          -1.360    -166.683    -202.390              0.000
                 RV_STNG_TRMD      0.581       0.294       0.010          -0.632            1.643           0.129          0.750                0.058           0.346          -0.101      34.416     -10.517              0.000
                  RV_STNG_ASC      0.458       0.167      -0.122          -0.611            1.357           0.091          0.500               -0.048           0.277          -0.196      24.173     -17.580              0.000
                  RV_TRMD_ASC      0.730       0.506       0.283          -0.391            1.777           0.205          1.000                0.033           0.500           0.075      65.800       8.832              0.000
                  RV_FRO_STNG      0.438       0.235       0.034          -0.662            1.538           0.080          0.750               -0.000           0.128          -0.210      15.356     -32.258              0.000
     Combo_A_plus_RV_FRO_INSW      1.602       1.350       1.097           0.513            2.690           0.749          1.000                0.733           1.498           1.153     151.020     114.121              0.000
```

## 3. Genuine Expanding-Window Train-Select-Test Purged CV (Fade Challengers B–H)

At each expanding fold (`min_train_bars=180`, `purge_bars=10`, `embargo_bars=2`), the selector inspects ONLY the purged training slice and picks the highest training Sharpe challenger to trade on the subsequent test slice:

```
 fold train_start  train_end test_start   test_end        selected sharpe_net max_drawdown entries expectancy
1.000  2024-01-02 2024-09-04 2024-09-19 2025-04-11    A_production      0.078       -0.108   5.000      0.001
2.000  2024-01-02 2025-04-01 2025-04-16 2025-11-03 H_adaptive_conv      1.959       -0.021   9.000      0.011
3.000  2024-01-02 2025-10-22 2025-11-06 2026-05-27 H_adaptive_conv      1.047       -0.092   5.000      0.016
4.000  2024-01-02 2026-05-14 2026-06-01 2026-12-15   D_moderate_h3      1.471       -0.034   5.000      0.018
```
