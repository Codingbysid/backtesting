# CCFA V2.2 — Nested Walk-Forward Selection & Mix Audit

> **Selection Bias Proof**: `V21_exploratory_FRO_INSW` selects `FRO_INSW` in hindsight across the full sample. `V22_nested_rv` freezes each 63-session outer block using ONLY inner chronological validation folds inside `[0 : start - 10]` scored at `1.5x` cost stress.

## 1. Outer Block Selection Log (63-Session Blocks, 10-Session Purge)

```
train_through decision_start decision_end selected_pair inner_best_sharpe_1_5x n_positive_pairs invvol_w_prod invvol_w_rv
   2024-12-16     2025-01-02   2025-04-03      FRO_INSW                  1.069            1.000         0.700       0.300
   2025-03-20     2025-04-04   2025-07-07      TRMD_ASC                  1.206            4.000         0.700       0.300
   2025-06-20     2025-07-08   2025-10-03      STNG_ASC                  1.220            4.000         0.700       0.300
   2025-09-19     2025-10-06   2026-01-05      STNG_ASC                  0.721            3.000         0.366       0.634
   2025-12-18     2026-01-06   2026-04-07      TRMD_ASC                  0.460            2.000         0.371       0.629
   2026-03-23     2026-04-08   2026-07-08      TRMD_ASC                  0.606            4.000         0.411       0.589
   2026-06-23     2026-07-09   2026-10-06      TRMD_ASC                  0.567            4.000         0.411       0.589
   2026-09-22     2026-10-07   2026-12-14      FRO_INSW                  0.548            4.000         0.474       0.526
```

## 2. V2.2 Performance Comparison (Outer Test Period `2025-01-02` to `2026-12-14`)

```
                Strategy Net_Sharpe Sharpe_1_5x_Costs Maximum_Drawdown   CAGR Genuine_Entries_Per_Week Independent_Events_Per_Week Annual_Fees Annual_Borrow       Recommendation
  V1_production_noborrow      1.544             1.419           -0.108  0.161                    0.146                       0.146       0.026         0.000 RESEARCH_DIVERSIFIER
           V1_production      1.541             1.414           -0.108  0.161                    0.146                       0.146       0.026         0.000 RESEARCH_DIVERSIFIER
V21_exploratory_FRO_INSW      0.775             0.534           -0.039  0.048                    0.117                       0.117       0.028         0.001 RESEARCH_DIVERSIFIER
           V22_nested_rv      0.019            -0.224           -0.086 -0.002                    0.136                       0.136       0.037         0.002               REJECT
        P2_80_20_prod_rv      1.520             1.349           -0.091  0.128                    0.214                       0.282       0.028         0.001 RESEARCH_DIVERSIFIER
        P3_70_30_prod_rv      1.472             1.275           -0.083  0.112                    0.214                       0.282       0.029         0.001 RESEARCH_DIVERSIFIER
      P4_80_20_basket_rv      1.572             1.372           -0.057  0.120                    0.214                       0.282       0.029         0.001 RESEARCH_DIVERSIFIER
      P5_70_30_basket_rv      1.508             1.282           -0.053  0.104                    0.214                       0.282       0.030         0.001 RESEARCH_DIVERSIFIER
         P6_70_30_mod_rv      1.492             1.261           -0.062  0.129                    0.301                       0.369       0.038         0.001      SHADOW_LOW_FREQ
       P7_invvol_prod_rv      0.985             0.753           -0.083  0.070                    0.214                       0.282       0.032         0.001 RESEARCH_DIVERSIFIER
   P8_gross_norm_prod_rv      1.070             0.805           -0.128  0.128                    0.214                       0.282       0.061         0.002               REJECT
```

## 3. Fixed-Share Drift vs Target-Weight Rebalancing Reconciliation

```
            Strategy approx_target_sharpe true_daily_rebal_sharpe fixed_drift_sharpe approx_annual_cost_bps true_rebal_annual_cost_bps drift_annual_cost_bps
       V1_production                1.541                   1.533              1.550                259.152                    267.711               259.509
       V22_nested_rv                0.019                  -0.014              0.061                384.762                    410.203               384.764
    P3_70_30_prod_rv                1.472                   1.455              1.469                293.635                    306.678               294.490
  S3_equity_reversal               -3.162                  -3.163             -3.163               5282.811                   5286.666              5286.666
V3_equal_budget_all7               -2.564                  -2.578             -2.578               1733.537                   1746.794              1746.794
  V3_nested_admitted                0.545                   0.537              0.570                556.110                    564.039               561.506
```

## 4. Matched Random Timing Controls (5,000 Draws)

- **V1_production**: observed Sharpe `1.541`, valid draws `5000` (rejected `0`), exceedances `110`, `p = 0.0222`
- **V22_nested_rv**: observed Sharpe `0.019`, valid draws `5000` (rejected `0`), exceedances `748`, `p = 0.1498`
