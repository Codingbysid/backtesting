# Event Alpha V7 — Bootstrap Report

Paired circular block bootstrap versus V7_0. 5,000 draws, seed 42. Intervals are exploratory and unadjusted for the seven V7 trials.

| Book | Delta Sharpe | 20-session 95% interval | 60-session 95% interval | Zero inside both |
|---|---:|---|---|---|
| V7_A | -0.068 | [-0.359, 0.227] | [-0.340, 0.236] | yes |
| V7_B | -0.042 | [-0.105, 0.018] | [-0.097, 0.006] | yes |
| V7_C | -0.284 | [-1.088, 0.474] | [-1.090, 0.496] | yes |
| V7_D costed | +0.236 | [-0.217, 0.702] | [-0.212, 0.683] | yes |
| V7_E | -2.686 | [-3.647, -1.720] | [-3.750, -1.658] | no |
| V7_F costed | -1.569 | [-2.057, -1.074] | not used for the decision | no |
| S3 | -1.035 | [-1.615, -0.453] | [-1.689, -0.424] | no |

V7_D is the only candidate with a positive Sharpe difference, and both intervals include zero. V7_E and V7_F are worse than V7_0 with intervals entirely below zero.

Deflated Sharpe with seven disclosed trials: V7_0 0.984, costed V7_D was not separately deflated after the mix-cost overlay. The uncosted V7_D DSR was 0.999. A high DSR does not override the frozen Sharpe and CAGR gates.

## Other sensitivity checks

V7_0 ex-best year is 2019. Removing that year's returns leaves Sharpe 0.917 and CAGR 7.90%. V7_0 worst drawdown runs from 2018-01-26 to 2018-12-24, -13.06%.

Costed V7_D best year is 2019 at 13.78%. The costed yearly path is in `ANNUAL_RETURNS.csv`.

V7_E beat 65% of 20 matched random hedged controls. The random-control median Sharpe was -1.818. V7_E Sharpe was -1.608. Both are deeply negative. V7_E also trails the S3 control Sharpe of 0.042.

Ex-best-five on V6_F, previously measured, left Sharpe 0.970. V7_0 matches that book.
