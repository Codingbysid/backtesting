# Cost & Execution Delay Sensitivity Report

Baseline transaction cost: `15.0 bps` per side (`30.0 bps` round-trip); stress tests at `1.5x` (`22.5 bps`/side), `2.0x` (`30.0 bps`/side), and `+1 bar` Next-Open delay.

| strategy           |   n_trades |   expectancy_bps |   full_net_sharpe |   sharpe_1_5x_cost |   sharpe_2_0x_cost |   sharpe_delay_1d |   max_dd_pct |
|:-------------------|-----------:|-----------------:|------------------:|-------------------:|-------------------:|------------------:|-------------:|
| S1_form4_cluster   |        168 |           242.66 |            0.4082 |             0.3846 |             0.3611 |            0.4248 |       -19.28 |
| S2_abn_vol_cont    |       1714 |            43.73 |            0.519  |             0.3527 |             0.1865 |            0.5524 |       -15.36 |
| S3_ind_dislocation |       1800 |             1.11 |            0.0519 |            -0.2872 |            -0.6254 |           -0.0896 |       -15.94 |
| Combined_3_Sleeves |       2773 |            36.81 |            0.5313 |             0.3209 |             0.1108 |            0.5073 |       -30.8  |
