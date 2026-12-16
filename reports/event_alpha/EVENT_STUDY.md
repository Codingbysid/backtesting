# Event Study & Full Trial Registry (Zero ML)

Tested **16** pre-registered combinations without tuning on the frozen `2025-2026` holdout.

| trial_id          | family             | params            |   dev_trades |   dev_sharpe |   dev_expect_bps |   full_trades |   full_trades_wk |   full_sharpe |   full_cagr_pct |   full_max_dd_pct |
|:------------------|:-------------------|:------------------|-------------:|-------------:|-----------------:|--------------:|-----------------:|--------------:|----------------:|------------------:|
| S1_form4_ins2_h10 | S1_form4_cluster   | min_ins=2,hold=10 |          159 |       0.1467 |            53.52 |           179 |            0.313 |        0.1856 |            0.93 |            -17.54 |
| S1_form4_ins2_h20 | S1_form4_cluster   | min_ins=2,hold=20 |          148 |       0.4249 |           257.24 |           168 |            0.294 |        0.4082 |            3.06 |            -19.28 |
| S1_form4_ins3_h10 | S1_form4_cluster   | min_ins=3,hold=10 |           59 |       0.1466 |            61.66 |            70 |            0.122 |        0.1631 |            0.35 |             -3.97 |
| S1_form4_ins3_h20 | S1_form4_cluster   | min_ins=3,hold=20 |           55 |       0.4949 |           365.36 |            66 |            0.115 |        0.4722 |            1.67 |             -6.55 |
| S2_vol_z2.0_h5    | S2_abn_vol_cont    | vol_z=2.0,hold=5  |         2026 |      -0.0409 |            -2.65 |          2482 |            4.339 |       -0.0468 |           -0.92 |            -35.67 |
| S2_vol_z2.0_h10   | S2_abn_vol_cont    | vol_z=2.0,hold=10 |         1643 |       0.6051 |            51.87 |          2012 |            3.517 |        0.5708 |            6.69 |            -23.65 |
| S2_vol_z2.5_h5    | S2_abn_vol_cont    | vol_z=2.5,hold=5  |         1633 |      -0.0963 |            -7.13 |          1998 |            3.493 |       -0.0936 |           -1.17 |            -29.01 |
| S2_vol_z2.5_h10   | S2_abn_vol_cont    | vol_z=2.5,hold=10 |         1406 |       0.5786 |            49.58 |          1714 |            2.997 |        0.519  |            5.5  |            -15.36 |
| S2_vol_z3.0_h5    | S2_abn_vol_cont    | vol_z=3.0,hold=5  |         1289 |      -0.1481 |           -11    |          1577 |            2.757 |       -0.2029 |           -1.84 |            -24.44 |
| S2_vol_z3.0_h10   | S2_abn_vol_cont    | vol_z=3.0,hold=10 |         1178 |       0.5402 |            54.74 |          1436 |            2.510 |        0.4407 |            4.33 |            -14.52 |
| S3_ind_z2.0_h5    | S3_ind_dislocation | ex_z=2.0,hold=5   |         1471 |      -0.0951 |            -5.45 |          1800 |            3.147 |        0.0519 |            0.13 |            -15.94 |
| S3_ind_z2.0_h10   | S3_ind_dislocation | ex_z=2.0,hold=10  |         1291 |       0.0681 |             4.78 |          1585 |            2.771 |        0.131  |            0.77 |            -20.99 |
| S3_ind_z2.5_h5    | S3_ind_dislocation | ex_z=2.5,hold=5   |          637 |       0.2273 |            12.27 |           758 |            1.325 |        0.2011 |            0.62 |             -8.78 |
| S3_ind_z2.5_h10   | S3_ind_dislocation | ex_z=2.5,hold=10  |          618 |       0.1991 |            18    |           737 |            1.288 |        0.1413 |            0.61 |            -14.74 |

## Matched Random-Entry Benchmark & Ex-Best Trade Checks (`Combined_3_Sleeves`)
- **Combined Observed Net Sharpe:** `0.5313` | **Matched Random Median Sharpe (`200` draws):** `0.4059` (`p95 = 0.6812`, empirical `p = 0.2400`)
- **Ex-Best-3 Trades:** Sharpe `0.4557` (expectancy `31.86 bps`)
- **Ex-Best-5 Trades:** Sharpe `0.4185` (expectancy `29.43 bps`)
- **SPY Buy-and-Hold Reference (`2016-2026`):** Sharpe `0.8581`, CAGR `14.03%`, Max DD `-32.05%`
