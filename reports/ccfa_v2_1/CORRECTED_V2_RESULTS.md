# Corrected CCFA V2 Results (Before vs After Phase 0 Fixes)

Re-ran `scripts/run_ccfa_v2_research.py` against the frozen V2 snapshot (`outputs/ccfa_v2/snapshot/`) after fixing exit-cost episode expectancy, trading-session non-overlapping spacing, missing-future-price `NaN` masking, and Sleeve H out-of-sample isolation.

## 1. Strategy Comparison: Before vs After Accounting Fixes

- Note: `H_admitted_on_first_60pct` is now evaluated **strictly on the final 40% out-of-sample slice** after admitting sleeves on the first 60% (so its Sharpe/expectancy reflect untouched subsequent performance rather than full-sample overlap).
- All other strategies preserve identical daily net Sharpe (`delta_sharpe = 0.000`), confirming daily mark-to-market execution already booked exit costs, while trade expectancy drops by the previously omitted exit cost.

```
                     name sharpe_net_before sharpe_net_after expectancy_before_bps expectancy_after_bps delta_expectancy_bps positive_folds_before positive_folds_after
       A_production_hold5             1.373            1.373               192.975              176.922              -16.053                 1.000                1.000
           B_static_hold1             0.678            0.678                53.461               36.615              -16.846                 0.500                0.500
           C_static_hold2             1.297            1.297               135.999              119.489              -16.510                 0.750                0.750
      D_adaptive_65_hold1             0.098            0.098                19.202                4.592              -14.610                 0.500                0.500
      E_adaptive_55_hold1            -0.113           -0.113                10.651               -3.808              -14.459                 0.250                0.250
        sleeve_B_friction             0.435            0.435                92.994               66.016              -26.979                 1.000                1.000
        sleeve_C_silent_1            -1.304           -1.304               -85.268             -110.739              -25.472                 0.000                0.000
        sleeve_C_silent_2            -1.538           -1.538              -165.167             -192.577              -27.409                 0.000                0.000
   sleeve_D_normalization            -0.517           -0.517               -13.801              -38.728              -24.927                 0.250                0.250
     F_fade_plus_friction             0.314            0.314                33.366               18.183              -15.183                 1.000                1.000
       G_fade_plus_silent            -0.533           -0.533                -4.063              -20.915              -16.852                 0.250                0.250
H_admitted_on_first_60pct             0.314           -0.340                33.366              -15.342              -48.708                 1.000                0.500
         research_default             1.285            1.285               207.325              192.135              -15.190                                           
  research_no_calm_filter             1.428            1.428               218.306              203.942              -14.364                                           
      research_no_ovx_cap             1.285            1.285               207.325              192.135              -15.190                                           
  research_no_calm_no_ovx             1.428            1.428               218.306              203.942              -14.364                                           
```

## 2. Event Study Comparison (`fade_FRO_USO`, News Bins `1.5:2` and `>=2`)

Fixing calendar-day spacing (`_nonoverlapping`) to exchange trading sessions and excluding unsettled tail rows changes event counts and eliminates artificial zero-gross tail losses:

```
horizon   bin n_before n_after delta_n n_independent_before n_independent_after delta_n_ind mean_net_before mean_net_after delta_mean_net_bps
 1.0000 1.5:2  21.0000 21.0000  0.0000              21.0000             21.0000      0.0000          0.0006         0.0006             0.0000
 1.0000   >=2  32.0000 32.0000  0.0000              32.0000             32.0000      0.0000          0.0026         0.0026             0.0000
 2.0000 1.5:2  21.0000 21.0000  0.0000              19.0000             19.0000      0.0000          0.0039         0.0039             0.0000
 2.0000   >=2  32.0000 32.0000  0.0000              25.0000             25.0000      0.0000          0.0059         0.0059             0.0000
 3.0000 1.5:2  21.0000 21.0000  0.0000              18.0000             16.0000     -2.0000          0.0051         0.0051             0.0000
 3.0000   >=2  32.0000 32.0000  0.0000              22.0000             21.0000     -1.0000          0.0102         0.0102             0.0000
 5.0000 1.5:2  21.0000 21.0000  0.0000              17.0000             16.0000     -1.0000          0.0080         0.0080             0.0000
 5.0000   >=2  32.0000 32.0000  0.0000              20.0000             19.0000     -1.0000          0.0188         0.0188             0.0000
```
