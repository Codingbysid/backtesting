# Event Alpha V2 — Signal, Year, Sector & Market-Regime Attribution (Retrospective)

## 1. Sleeve Attribution (`base` S1+S2 vs. `sector` Filter)
### Inside `base` (S1 + S2)
| sleeve           |   trades |   win_rate_pct |   mean_net_bps |   tot_pnl_bps |
|:-----------------|---------:|---------------:|---------------:|--------------:|
| S1_form4_cluster |      149 |          67.11 |         233.15 |        2827.7 |
| S2_abn_vol_cont  |     1658 |          52.59 |          45.12 |        6100.6 |

### Inside `sector` (S1 + Sector-Confirmed S2)
| sleeve           |   trades |   win_rate_pct |   mean_net_bps |   tot_pnl_bps |
|:-----------------|---------:|---------------:|---------------:|--------------:|
| S1_form4_cluster |      155 |          67.74 |         234.38 |        2949.3 |
| S2_abn_vol_cont  |     1288 |          54.35 |          68.07 |        7117.2 |

## 2. Calendar-Year Attribution (`base`)
|   year |   trades |   win_rate_pct |   mean_net_bps |   tot_pnl_bps |
|-------:|---------:|---------------:|---------------:|--------------:|
|   2016 |      143 |          60.14 |          96.1  |        1113.8 |
|   2017 |      159 |          54.09 |          79.48 |         997.1 |
|   2018 |      161 |          45.96 |         -68.11 |        -900.4 |
|   2019 |      151 |          64.9  |          92.99 |        1153.7 |
|   2020 |      191 |          49.21 |          78.89 |        1111.3 |
|   2021 |      187 |          55.61 |         148.85 |        2308.2 |
|   2022 |      154 |          50    |          13.68 |         246.8 |
|   2023 |      169 |          53.25 |          76.6  |        1070.9 |
|   2024 |      169 |          53.85 |          64.15 |         906.6 |
|   2025 |      174 |          54.02 |          14.07 |         210.2 |
|   2026 |      149 |          52.35 |          59.43 |         710.2 |

## 3. Sector Attribution (`base`, unmapped tickers = `0`)
| sector                |   trades |   win_rate_pct |   mean_net_bps |   tot_pnl_bps |
|:----------------------|---------:|---------------:|---------------:|--------------:|
| CommunicationServices |      176 |          50    |          -5.74 |        -118.9 |
| ConsumerDiscretionary |      187 |          52.94 |          65.01 |        1013.8 |
| ConsumerStaples       |      119 |          52.94 |          -6.3  |         -49.6 |
| Energy                |      203 |          52.22 |          38.9  |         715.5 |
| Financials            |      151 |          62.91 |         129.04 |        1576.7 |
| Healthcare            |      165 |          49.09 |          -0.14 |           1.2 |
| Industrials           |      171 |          53.8  |          62.18 |         921.9 |
| Materials             |      173 |          55.49 |          95.99 |        1369.9 |
| RealEstate            |      118 |          50.85 |          -1.98 |         -53.7 |
| Technology            |      245 |          58.37 |         182.47 |        3530.1 |
| Utilities             |       99 |          49.49 |           0.89 |          21.5 |

## 4. Market-Regime Diagnostic (`SPY > 200d SMA` vs. `<= 200d SMA`)
| book   | regime        |   sessions |   ann_sharpe |   ann_ret_pct |
|:-------|:--------------|-----------:|-------------:|--------------:|
| S1     | SPY_gt_SMA200 |       2139 |       1.054  |          2.97 |
| S1     | SPY_le_SMA200 |        614 |       0.2811 |          4.66 |
| S2     | SPY_gt_SMA200 |       2139 |       0.7776 |          9.01 |
| S2     | SPY_le_SMA200 |        614 |      -0.3708 |         -4.35 |
| base   | SPY_gt_SMA200 |       2139 |       0.9389 |         11.18 |
| base   | SPY_le_SMA200 |        614 |      -0.0092 |         -0.18 |
| sector | SPY_gt_SMA200 |       2139 |       1.0383 |         11.81 |
| sector | SPY_le_SMA200 |        614 |       0.1431 |          2.63 |
| trend  | SPY_gt_SMA200 |       2139 |       0.896  |         10.52 |
| trend  | SPY_le_SMA200 |        614 |      -0.0049 |         -0.09 |
