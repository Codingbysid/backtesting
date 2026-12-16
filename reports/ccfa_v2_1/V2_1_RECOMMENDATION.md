# Phase 7 — CCFA V2.1 Final Recommendation

## 1. Frequency vs Performance Frontier

```
                         name                 family independent_events_per_week entries_per_week sharpe_net sharpe_1_5x max_drawdown expectancy positive_folds passes_all_targets
     Combo_A_plus_RV_FRO_INSW phase7_portfolio_combo                       0.183            0.183      1.602       1.350       -0.132      0.017          1.000              0.000
                 A_production      phase2_challenger                       0.124            0.124      1.373       1.241       -0.108      0.018          1.000              0.000
                D_moderate_h3      phase2_challenger                       0.182            0.182      1.342       1.180       -0.081      0.013          0.750              0.000
 P4_CrudeBasket4_A_production phase4_universe_basket                       0.130            0.124      1.333       1.180       -0.066      0.016          1.000              0.000
              H_adaptive_conv      phase2_challenger                       0.169            0.169      1.263       1.146       -0.092      0.014          1.000              0.000
              G_adaptive_hold      phase2_challenger                       0.169            0.169      1.239       1.113       -0.092      0.016          1.000              0.000
                B_moderate_h5      phase2_challenger                       0.169            0.169      1.146       1.013       -0.118      0.014          0.750              0.000
                  E_strong_h7      phase2_challenger                       0.111            0.111      1.134       1.039       -0.118      0.021          1.000              0.000
            C_intermediate_h5      phase2_challenger                       0.130            0.130      1.106       0.994       -0.118      0.017          0.750              0.000
P4_CrudeBasket4_B_moderate_h5 phase4_universe_basket                       0.189            0.170      1.090       0.931       -0.094      0.012          1.000              0.000
   P4_AllTanker7_A_production phase4_universe_basket                       0.130            0.124      1.087       0.932       -0.083      0.013          0.750              0.000
               F_extended_h10      phase2_challenger                       0.098            0.098      1.082       0.994       -0.134      0.021          0.750              0.000
                  RV_FRO_INSW  phase5_relative_value                       0.111            0.111      1.006       0.776       -0.053      0.012          1.000              0.000
  P4_AllTanker7_B_moderate_h5 phase4_universe_basket                       0.189            0.170      0.901       0.735       -0.090      0.010          0.750              0.000
                  RV_TRMD_ASC  phase5_relative_value                       0.124            0.124      0.730       0.506       -0.096      0.010          1.000              0.000
                 RV_STNG_TRMD  phase5_relative_value                       0.130            0.130      0.581       0.294       -0.097      0.006          0.750              0.000
                  RV_STNG_ASC  phase5_relative_value                       0.111            0.111      0.458       0.167       -0.056      0.004          0.500              0.000
                  RV_FRO_STNG  phase5_relative_value                       0.124            0.124      0.438       0.235       -0.117      0.006          0.750              0.000
                   RV_FRO_DHT  phase5_relative_value                       0.144            0.144      0.241      -0.136       -0.116      0.002          0.750              0.000
                   RV_FRO_TNK  phase5_relative_value                       0.111            0.111      0.002      -0.201       -0.099     -0.000          0.500              0.000
                   RV_DHT_TNK  phase5_relative_value                       0.104            0.104     -0.365      -0.554       -0.177     -0.006          0.250              0.000
                  RV_DHT_INSW  phase5_relative_value                       0.091            0.091     -0.707      -0.870       -0.255     -0.013          0.250              0.000
                  RV_TNK_INSW  phase5_relative_value                       0.111            0.111     -1.182      -1.392       -0.241     -0.015          0.250              0.000
```

## 2. Candidate Selections Against Predeclared Targets

Targets: `Net Sharpe >= 1.40`, `|Max DD| <= 12%`, `Expectancy > 0`, `Sharpe @ 1.5x > 0`, `Positive Folds >= 75%`, `Positive Ex-Best-1 & Ex-Best-3`.
Candidates clearing ALL 6 targets simultaneously: `None` (Pass count: `0`).

1. **Highest robust net Sharpe candidate**: `A_production` (Net Sharpe `1.373`, 1.5x cost Sharpe `1.241`, Max DD `-10.81%`, `0.124` independent events/wk, Passes all targets: `False`).
2. **Lowest drawdown credible candidate**: `RV_FRO_INSW` (Max DD `-5.31%`, Net Sharpe `1.006`, 1.5x cost Sharpe `0.776`).
3. **Highest frequency positive-expectancy candidate**: `P4_AllTanker7_B_moderate_h5` (`0.189` independent events/wk, Net Sharpe `0.901`, Expectancy `95.8 bps`).
4. **Best incremental addition to production**: `RV_FRO_INSW` (Net Sharpe `1.006`, correlation with Production A `-0.026`, Max DD `-5.31%`).
5. **Is 2–3 independent entries per week realistic?**: **NO** on the current signal and tanker universe. Rare extreme headline spikes (`news_z >= 1.5` to `>= 2.0`) occur ~0.12–0.28 independent times per week, and expanding to correlated tanker peers increases breadth/diversification rather than independent event count. Higher-frequency tanker pair RV signals suffer from realistic 25–30 bps transaction costs + borrow drag and structural beta shifts.

## 3. Verdict

- **Keep V1 paper account running unchanged.**
- **Promotion status**: `DO NOT PROMOTE TO LIVE — CONTINUE SHADOW / MULTI-STRATEGY RESEARCH`.
