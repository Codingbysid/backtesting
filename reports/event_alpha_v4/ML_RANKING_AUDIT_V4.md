# Event Alpha V4 — Expanding Purged OOS ML Ranking Audit

Model: `E[R_net] = P(win) * mu_pos - (1 - P(win)) * mu_neg - cost_rt`  
- Classifier: `SimpleImputer(median) -> StandardScaler -> LogisticRegression(C=0.1)`  
- Magnitude regressors: `SimpleImputer(median) -> StandardScaler -> Ridge(alpha=50.0)`  
- Purge rule: Every training trade strictly satisfies `exit_date <= train_end_date` (zero overlap even for 60d `S1` holds).  
- Frozen `2025-2026` holdout: Scored ONCE using the model trained strictly on resolved trades exiting on or before the last bar of `2024`.

## Overall Out-of-Sample Calibration
- Candidate events scored: `2333` (`admitted = 1791`)
- ROC-AUC (`P(win)`): `0.4953`
- Brier Score (`P(win)`): `0.2556`
- Spearman IC (`E[R_net]` vs realized net return): `-0.0000`
- Admitted avg realized net return: `+156.0 bps` vs Rejected: `+163.7 bps`

## Per-Fold OOS Metrics
```
         fold_id  n_candidates  n_admitted  admit_rate_pct    auc  brier  ic_spearman  all_avg_net_bps  adm_avg_net_bps
FROZEN_2025_2026           576         506            87.8 0.4875 0.2538      -0.0037             90.7            101.3
           WF_01           101          85            84.2 0.6379 0.2549       0.4048            -39.5             39.5
           WF_02           110         110           100.0 0.5320 0.2745       0.1313             -0.8             -0.8
           WF_03            70          59            84.3 0.4907 0.2381      -0.0250            211.1            194.4
           WF_04            85          69            81.2 0.5447 0.2268       0.1765            187.4            218.0
           WF_05           155         109            70.3 0.7574 0.2215       0.4245            171.8            527.5
           WF_06           163          14             8.6 0.6130 0.2769       0.1736            481.1           1002.8
           WF_07           172          52            30.2 0.4572 0.2548      -0.0927            241.7            148.3
           WF_08           149         118            79.2 0.3947 0.2531      -0.1759            217.1            176.0
           WF_09           137         137           100.0 0.5174 0.3476      -0.0734           -205.3           -205.3
           WF_10           108         107            99.1 0.5446 0.2450       0.1381            234.5            226.8
           WF_11           129         108            83.7 0.5370 0.2475       0.0432            204.8            209.6
           WF_12           134         102            76.1 0.5302 0.2496      -0.0486            196.1            184.5
           WF_13           117         106            90.6 0.5448 0.2384       0.1879            164.2            217.0
           WF_14           127         109            85.8 0.5153 0.2352       0.1430            323.8            345.5
```

### Standardized Coefficients (FROZEN_2025_2026, train_end=2024-12-31, n_train=2038)

```
          feature  logreg_p_win  ridge_mu_pos  ridge_mu_neg
           ret_3d       -0.2488       -0.0238       -0.0021
            is_s4       -0.1516       -0.0117       -0.0007
       spy_vol_20        0.1275       -0.0005       -0.0021
       lag_vol_20        0.1067        0.0340        0.0137
          dv_z_60        0.1054       -0.0033       -0.0023
            is_s1        0.0770        0.0142        0.0043
rel_sector_ret_1d        0.0632        0.0001        0.0036
          dv_z_20        0.0530        0.0062        0.0032
        close_loc       -0.0392       -0.0006       -0.0052
    dist_200d_sma       -0.0241        0.0104        0.0103
           gap_1d       -0.0153        0.0053       -0.0047
    spy_trend_200        0.0073       -0.0041       -0.0098
  mom_126_21_rank        0.0055       -0.0032       -0.0083
```

