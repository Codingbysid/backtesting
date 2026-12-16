# Beta decomposition

Control daily net return on SPY open-to-open: beta 0.518, annualized alpha 2.21%.

Half and full hedges short that estimated beta with SPY. The short pays a disclosed 50 bps borrow fee and a 1.30% dividend yield, plus 1 bp per side when the hedge changes. Gross exposure of longs plus the hedge is capped at 100%, so a full hedge also shrinks the longs.

```
           name net_sharpe max_dd  beta alpha_ann sr_1_5x
   V3-A control      0.736 -0.268 0.518     0.022   0.613
V3-D half hedge      0.393 -0.146 0.244    -0.002   0.182
V3-E full hedge     -0.232 -0.210 0.022    -0.017  -0.523
```
