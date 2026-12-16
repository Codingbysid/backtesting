# Signal event study

Forward return is open[t+1+h] / open[t+1] - 1. Net subtracts one full round trip at 25/25/5 bps. Cells in the heatmap need at least 15 overlapping days.

Headline fade, 1 session, by news bin:

```
    bin       n n_independent mean_gross mean_net hit_rate
  <-1.5  19.000        19.000      0.001   -0.002    0.474
-1.5:-1  71.000        71.000     -0.006   -0.009    0.254
-1:-0.5 146.000       146.000      0.002   -0.001    0.397
 -0.5:0 236.000       236.000      0.000   -0.003    0.436
  0:0.5 102.000       102.000      0.001   -0.002    0.441
  0.5:1  63.000        63.000     -0.001   -0.004    0.460
  1:1.5  33.000        33.000     -0.000   -0.003    0.424
  1.5:2  21.000        21.000      0.004    0.001    0.571
    >=2  32.000        32.000      0.006    0.003    0.531
```

Long both tankers, 1 session, by buoy bin:

```
    bin       n n_independent mean_gross mean_net hit_rate
  <-1.5  24.000        24.000      0.004   -0.001    0.417
-1.5:-1  73.000        73.000      0.001   -0.004    0.425
-1:-0.5 175.000       175.000      0.003   -0.002    0.469
 -0.5:0 148.000       148.000      0.001   -0.004    0.399
  0:0.5 111.000       111.000      0.001   -0.004    0.432
  0.5:1  86.000        86.000     -0.002   -0.007    0.372
  1:1.5  55.000        55.000     -0.000   -0.005    0.382
  1.5:2  25.000        25.000     -0.005   -0.010    0.320
    >=2  26.000        26.000      0.004   -0.001    0.538
```

Fade heatmap (mean net, 1 session) is `fade_heatmap_h1.csv`. The full grid is `event_study.csv`.

