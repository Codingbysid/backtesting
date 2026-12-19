# Event Alpha V4 — Cost Stress, Risk Decomposition & Robustness Report

Strict baseline cost: `15 bps/side` (`30 bps` round-trip). All strategies enforce `gross <= 100%`, `single_pos <= 10%`, `sector <= 30%`, `concurrent <= 15` on every bar.

## Cost Stress, Execution Delay, Sensitivity & Random-Entry Control
```
                  strategy  avg_gross_pct  max_gross_pct  max_concurrent  annual_cost_pct  net_sharpe  sr_1_5x  sr_2_0x  sr_delay_1d  ex_best5_sr  ex_best_year_sr  best_year  boot_diff_vs_anchor  boot_ci95_low  boot_ci95_high  rand_median_sr  rand_p95_sr  p_random  spy_beta  alpha_ann_pct
          V4_0_anchor_v3c8          37.46          100.0              13             2.89      0.8713   0.6916   0.5121       0.9016       0.7701           0.7255       2021               0.0000         0.0000          0.0000          0.4693       0.7443     0.015    0.2846           2.86
   V4_A_s1_60d_s2_pead_raw          53.73          100.0              13             1.40      0.7302   0.6835   0.6368       0.7888       0.6262           0.7621       2020              -0.1411        -0.5595          0.2870          0.6504       0.8787     0.230    0.6386           1.64
  V4_B_s4_mom_pullback_raw          49.37          100.0              13             1.88      0.7102   0.6544   0.5986       0.7351       0.6057           0.5671       2021              -0.1611        -0.7252          0.4057          0.4723       0.7033     0.045    0.7239           1.38
       V4_C_tri_sleeve_raw          74.67          100.0              13             2.33      0.9539   0.8922   0.8303       0.9634       0.8589           0.8549       2021               0.0827        -0.3649          0.5534          0.7653       0.9777     0.060    0.9112           4.70
       V4_D_tri_sleeve_vt8          43.65          100.0              13             1.95      0.9889   0.8805   0.7722       1.0166       0.8684           0.8877       2024               0.1176        -0.3356          0.5462          0.7144       0.9740     0.050    0.3673           3.56
      V4_E_tri_sleeve_vt10          51.57          100.0              13             2.18      0.9969   0.8959   0.7948       1.0171       0.8843           0.9005       2024               0.1256        -0.3324          0.5519          0.7313       0.9911     0.040    0.4468           4.24
V4_F_tri_sleeve_invvol_vt8          44.24          100.0              13             1.79      0.9583   0.8530   0.7476       1.0090       0.8390           0.8727       2024               0.0871        -0.3740          0.5177          0.7144       0.9740     0.065    0.3549           2.95
            V4_G_regml_vt8          36.23          100.0              13             1.71      0.7635   0.6590   0.5544       0.6966       0.6245           0.6470       2025               0.0355        -0.4875          0.5599          0.6589       0.9753     0.170    0.3295           1.43
```

## Unscaled Tri-Sleeve Attribution (`V4_C_tri_sleeve_raw`)
```
              sleeve  n_trades  total_gross_pnl_pct  daily_sharpe_gross  spy_beta  alpha_ann_pct  active_days_pct
S1_form4_cluster_60d       111                53.25              0.7697    0.2406           1.37            92.95
     S2_pead_gap_20d       344                49.42              0.6652    0.1936           1.70            83.69
 S4_mom_pullback_20d       588               119.24              0.9228    0.4771           3.96            90.23
```

Pairwise daily gross return correlation (`V4_C`):
```
sleeve                S1_form4_cluster_60d  S2_pead_gap_20d  S4_mom_pullback_20d
sleeve                                                                          
S1_form4_cluster_60d                1.0000           0.3303               0.3921
S2_pead_gap_20d                     0.3303           1.0000               0.2610
S4_mom_pullback_20d                 0.3921           0.2610               1.0000
```

## Key Risk & Statistical Notes
- **Survivorship bias:** The `121`-equity universe consists of surviving liquid S&P names; hence the matched random-entry benchmark (`200` draws using identical daily entry count, hold length, universe, and vol targeting) is the critical null hypothesis check beyond `SR > 0`.
- **Multiple testing:** Cumulative DSR trial count is `37` (`16` Phase 1 + `2` V2 + `11` V3 overlays beyond anchor + `8` V4 strategies). Both `N=8` (V4 standalone) and `N=37` (cumulative) DSR values are reported.
- **Data boundary:** SEC Form 4 filings end on `signal_date = 2026-03-20` (SEC `2026q2`/`q3` ZIPs unavailable). Column `sec_matched_sr` isolates performance through `2026-03-20`.
