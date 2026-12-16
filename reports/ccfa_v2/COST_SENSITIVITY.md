# Cost sensitivity

A fade round trip is 30 bps. A friction round trip is 50 bps. `sharpe_1_5x` restates the same weights at 1.5 times those costs.

```
                     name sharpe_net sharpe_1_5x annual_cost expectancy
       A_production_hold5      1.373       1.241       0.022      0.019
           B_static_hold1      0.678       0.363       0.027      0.005
           C_static_hold2      1.297       1.105       0.024      0.014
      D_adaptive_65_hold1      0.098      -0.250       0.100      0.002
      E_adaptive_55_hold1     -0.113      -0.512       0.125      0.001
        sleeve_B_friction      0.435       0.274       0.041      0.009
        sleeve_C_silent_1     -1.304      -1.566       0.048     -0.009
        sleeve_C_silent_2     -1.538      -1.722       0.044     -0.017
   sleeve_D_normalization     -0.517      -0.842       0.065     -0.001
     F_fade_plus_friction      0.314      -0.024       0.122      0.003
       G_fade_plus_silent     -0.533      -0.965       0.144     -0.000
H_admitted_on_first_60pct      0.314      -0.024       0.122      0.003
```
