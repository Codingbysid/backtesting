# Final decision

**REJECT**

No overlay clears every acceptance gate. The 8% volatility target is the strongest risk result: it keeps 2.52 trades a week, raises net Sharpe from 0.736 to 0.871, and cuts the drawdown from -26.8% to -9.2%. It still misses 1.40. The paired bootstrap of that Sharpe gap versus the control includes zero, so the Sharpe lift is not a 95% result.

A constant 50% cut leaves Sharpe unchanged at 0.736 and only gets the drawdown to -14.2%. The vol target beats that cash cut on both Sharpe and drawdown. A full SPY hedge takes beta from 0.52 to about 0.02 and turns Sharpe negative, so most of the historical profit was market exposure. Annualized control alpha is about 2.2%.

The positive-fold column in the table is a daily-block stability check, not the published event-level walk-forward. The sector book's published fold rate remains 71.4%.

Highest Sharpe in the set: `V3-C vol target 8%` at 0.871, drawdown -9.19%, beta 0.285.

The sector entry rule is unchanged. These results are retrospective.

```
               name net_sharpe max_dd trades_per_week  beta alpha_ann sr_1_5x positive_folds
       V3-A control      0.736 -0.268           2.523 0.518     0.022   0.613          0.778
   V3-B inverse vol      0.750 -0.143           2.521 0.311     0.014   0.578          0.778
 V3-C vol target 8%      0.871 -0.092           2.523 0.285     0.029   0.692          0.778
V3-C vol target 10%      0.833 -0.114           2.523 0.329     0.027   0.664          0.778
V3-C vol target 12%      0.823 -0.135           2.523 0.359     0.028   0.662          0.778
    V3-C static 50%      0.736 -0.142           2.523 0.259     0.011   0.613          0.778
    V3-C static 70%      0.736 -0.195           2.523 0.363     0.015   0.613          0.778
    V3-C static 85%      0.736 -0.232           2.523 0.440     0.019   0.613          0.778
    V3-D half hedge      0.393 -0.146           2.523 0.244    -0.002   0.182          0.556
    V3-E full hedge     -0.232 -0.210           2.523 0.022    -0.017  -0.523          0.333
   V3-F sector risk      0.518 -0.245           2.523 0.402    -0.003   0.387          0.667
      V3-G combined      0.139 -0.103           2.521 0.112    -0.010  -0.127          0.389
```
