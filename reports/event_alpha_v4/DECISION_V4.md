# Event Alpha V4 — Decision Report

**Verdict:** `RESEARCH_CANDIDATE_NOT_READY`  
**Retrospective Disclosure:** All results below use the cached `2016-01-04` to `2026-12-15` OHLCV panel (`121` surviving equities, survivorship bias applies) and SEC Form 4 filings (`2016-01-06` to `2026-03-19`, signal dates through `2026-03-20`; no filings fabricated after `2026-03-20`). Zero parameters were tuned on `2025-2026`. Production V1, CCFA P4/P6, shadow DBs, AWS, and committed `reports/event_alpha_v3/` were untouched.

## Benchmark & Anchor Reconciliation
- **SPY buy-and-hold (`2016–2026`):** Sharpe `0.8581`, CAGR `14.03%`, Max DD `-32.05%`
- **`V4_0_anchor_v3c8` (exact `4cf89ac` `V3-C vol target 8%`):** Sharpe `0.8713` (expected `0.8713`), Max DD `-9.19%` (expected `-9.19%`) — reconciled.

## Top Result Summary
- **Highest Full-Period Net Sharpe:** `V4_E_tri_sleeve_vt10` — SR `0.9969` (post-warmup `0.9015`, frozen 2025–26 `0.8756`), DD `-13.36%`, `1.823` trades/wk, beta `0.447`, ann. alpha `+4.24%`, `1.5x` SR `0.8959`, WF pos `77.8%`, `p_random=0.0400`, DSR(N=8) `0.9657`, DSR(N=37) `0.8701`. Gates cleared: `4/7` (exp>=60bp, sr_1.5x>0, wf>=75%, p_rand<0.05).
- **Highest Post-Warmup (`2018-01-10`–`2026-12-15`) Net Sharpe:** `V4_C_tri_sleeve_raw` — post-warmup SR `0.9156`, DD `-34.19%`.

## Full Strategy Comparison Table

```
                  strategy  n_trades  trades_per_week  freq_pass_2_3  net_sharpe  post_warmup_sr  frozen_25_26_sr  cagr_pct  max_dd_pct  expectancy_bps  spy_beta  alpha_ann_pct  sr_1_5x  wf_pos_all_pct  p_random  dsr_v4_n8  dsr_cum_n37
          V4_0_anchor_v3c8      1443            2.523           True      0.8713          0.8103           0.5987      6.92       -9.19           85.93    0.2846           2.86   0.6916            77.8     0.015     0.9227       0.7650
   V4_A_s1_60d_s2_pead_raw       616            1.077          False      0.7302          0.6890           0.3137     10.32      -27.89          231.51    0.6386           1.64   0.6835            66.7     0.230     0.8295       0.6003
  V4_B_s4_mom_pullback_raw       846            1.479          False      0.7102          0.6927           0.7237     11.09      -30.17          178.27    0.7239           1.38   0.6544            72.2     0.045     0.8080       0.5733
       V4_C_tri_sleeve_raw      1043            1.823          False      0.9539          0.9156           0.8962     17.58      -34.19          224.64    0.9112           4.70   0.8922            83.3     0.060     0.9521       0.8359
       V4_D_tri_sleeve_vt8      1043            1.823          False      0.9889          0.9081           0.9155      8.88      -11.23          224.64    0.3673           3.56   0.8805            77.8     0.050     0.9636       0.8643
      V4_E_tri_sleeve_vt10      1043            1.823          False      0.9969          0.9015           0.8756     10.71      -13.36          224.64    0.4468           4.24   0.8959            77.8     0.040     0.9657       0.8701
V4_F_tri_sleeve_invvol_vt8      1043            1.823          False      0.9583          0.8289           1.0936      8.07      -13.10          224.64    0.3549           2.95   0.8530            77.8     0.065     0.9544       0.8407
            V4_G_regml_vt8       939            2.011           True      0.7635          0.8458           0.8427      6.08      -10.75          153.68    0.3295           1.43   0.6590            77.8     0.170     0.8548       0.6415
```

## Acceptance Gates Checklist (Target: `2-3/wk`, `SR >= 1.40`, `DD >= -12%`, `exp >= 60bp`, `1.5x SR > 0`, `WF >= 75%`, `p_random < 0.05`)

- **`V4_0_anchor_v3c8`**: `6/7` gates (freq_2_3, dd>=-12%, exp>=60bp, sr_1.5x>0, wf>=75%, p_rand<0.05)
- **`V4_A_s1_60d_s2_pead_raw`**: `2/7` gates (exp>=60bp, sr_1.5x>0)
- **`V4_B_s4_mom_pullback_raw`**: `3/7` gates (exp>=60bp, sr_1.5x>0, p_rand<0.05)
- **`V4_C_tri_sleeve_raw`**: `3/7` gates (exp>=60bp, sr_1.5x>0, wf>=75%)
- **`V4_D_tri_sleeve_vt8`**: `4/7` gates (dd>=-12%, exp>=60bp, sr_1.5x>0, wf>=75%)
- **`V4_E_tri_sleeve_vt10`**: `4/7` gates (exp>=60bp, sr_1.5x>0, wf>=75%, p_rand<0.05)
- **`V4_F_tri_sleeve_invvol_vt8`**: `3/7` gates (exp>=60bp, sr_1.5x>0, wf>=75%)
- **`V4_G_regml_vt8`**: `5/7` gates (freq_2_3, dd>=-12%, exp>=60bp, sr_1.5x>0, wf>=75%)

## Sleeve Attribution & Daily Return Correlation (`V4_D_tri_sleeve_vt8`)

```
              sleeve  n_trades  total_gross_pnl_pct  daily_sharpe_gross  spy_beta  alpha_ann_pct  active_days_pct
S1_form4_cluster_60d       111                28.77              0.8825    0.0909           1.31            92.95
     S2_pead_gap_20d       344                25.91              0.6443    0.0838           1.15            83.69
 S4_mom_pullback_20d       588                64.08              1.0023    0.1926           3.06            90.23
```

Pairwise daily gross return correlation:
```
sleeve                S1_form4_cluster_60d  S2_pead_gap_20d  S4_mom_pullback_20d
sleeve                                                                          
S1_form4_cluster_60d                1.0000           0.2496               0.2680
S2_pead_gap_20d                     0.2496           1.0000               0.2277
S4_mom_pullback_20d                 0.2680           0.2277               1.0000
```

## Deliverables
- `reports/event_alpha_v4/STRATEGY_COMPARISON_V4.csv`
- `reports/event_alpha_v4/TRIAL_REGISTRY_V4.csv`
- `reports/event_alpha_v4/WALK_FORWARD_V4.md`
- `reports/event_alpha_v4/COST_AND_RISK_V4.md`
- `reports/event_alpha_v4/ML_RANKING_AUDIT_V4.md`
- `outputs/event_alpha_v4/event_alpha_v4_dashboard.html`
- `outputs/event_alpha_v4/ml_audit_v4.csv`
