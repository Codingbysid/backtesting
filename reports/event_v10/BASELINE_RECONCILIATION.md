# Event Alpha V10 — Baseline Reconciliation (V9_0, V9_1, V9_2)

**Overall Reconciliation Status:** `PASS`

Reproduced directly via read-only calls to `src.event_alpha_v81.inputs.load_research_inputs`, `src.event_alpha_v9.run.build_specs`, and `src.event_alpha_v9.run.simulate` against committed `reports/event_v9/STRATEGY_COMPARISON.csv` (tolerance `1e-5` on Sharpe, excess Sharpe, CAGR, and max drawdown).

```
book  expected_sharpe  actual_sharpe  sharpe_diff  expected_excess_sr  actual_excess_sr  expected_cagr  actual_cagr    cagr_diff  expected_max_dd  actual_max_dd      dd_diff  expected_entries  calendar_weeks    ending_nav         fees     interest  avg_physical_cash  reconciled
V9_0         1.521935       1.521935 6.661338e-16            1.078528          1.078528       0.083376     0.083376 5.551115e-17        -0.063614      -0.063614 1.387779e-17              1133             572 239854.263922 22100.631543  7707.541659           0.231561        True
V9_1         1.181846       1.181846 4.440892e-16            0.918341          0.918341       0.107769     0.107769 1.387779e-17        -0.124233      -0.124233 5.551115e-17              1133             572 305907.768516 41577.690898 21446.470734           0.527573        True
V9_2         1.482129       1.482129 8.881784e-16            1.085366          1.085366       0.090768     0.090768 0.000000e+00        -0.072717      -0.072717 5.551115e-17              1133             572 258351.573975 26965.072761 11891.372672           0.324815        True
```
