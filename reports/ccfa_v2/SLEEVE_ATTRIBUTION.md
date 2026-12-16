# Sleeve attribution

Sleeves admitted on the first 60% of sessions (positive expectancy, at least 5 entries): ['D_adaptive_65_hold1', 'sleeve_B_friction'].

Sleeve D shorts the tankers. The result below is price PnL after the 25 bps slippage. It does not include borrow, locate, or dividends, so it is not an executable short.

Sleeve C versus 200 random 1-day tanker entries with the same entry count: share of random books with a Sharpe at least as high as Sleeve C is 0.95.

```
                     name sharpe_net entries_per_week expectancy max_drawdown annual_cost sharpe_1_5x
        sleeve_B_friction      0.435            0.156      0.009       -0.131       0.041       0.274
        sleeve_C_silent_1     -1.304            0.182     -0.009       -0.281       0.048      -1.566
        sleeve_C_silent_2     -1.538            0.169     -0.017       -0.403       0.044      -1.722
   sleeve_D_normalization     -0.517            0.248     -0.001       -0.272       0.065      -0.842
     F_fade_plus_friction      0.314            0.645      0.003       -0.247       0.122      -0.024
       G_fade_plus_silent     -0.533            0.795     -0.000       -0.337       0.144      -0.965
H_admitted_on_first_60pct      0.314            0.645      0.003       -0.247       0.122      -0.024
```
