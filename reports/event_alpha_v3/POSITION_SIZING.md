# Position sizing

Inverse volatility sets the entry weight to `(8.33% x 25% reference vol) / trailing 20-day vol`, capped at 10%. The vol window ends the day before entry. A missing vol falls back to the original weight.

```
            name net_sharpe max_dd trades_per_week  avg_gross sr_1_5x
    V3-A control      0.736 -0.268           2.523   0.478295   0.613
V3-B inverse vol      0.750 -0.143           2.521   0.392543   0.578
```
