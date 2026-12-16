# Volatility targeting

The scale is `min(1, target / trailing 20-day unscaled portfolio vol)` and never levers up. Static 50/70/85% books are the cash comparison: same trades, smaller constant weights, no daily resizing.

```
               name net_sharpe max_dd  avg_gross  annual_cost sr_1_5x
       V3-A control      0.736 -0.268   0.478295     0.032674   0.613
 V3-C vol target 8%      0.871 -0.092   0.374587     0.028856   0.692
V3-C vol target 10%      0.833 -0.114   0.412897     0.030557   0.664
V3-C vol target 12%      0.823 -0.135   0.434712     0.031279   0.662
    V3-C static 50%      0.736 -0.142   0.239147     0.016337   0.613
    V3-C static 70%      0.736 -0.195   0.334806     0.022872   0.613
    V3-C static 85%      0.736 -0.232   0.406550     0.027773   0.613
```
