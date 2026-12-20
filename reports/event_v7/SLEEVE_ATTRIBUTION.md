# Event Alpha V7 — Sleeve Attribution

Measured on the reproduced V6_F book and on standalone sleeve books using the same constraints. These figures were computed before the V7 candidate protocol was frozen.

## Why S4 supplied half the P&L

| Sleeve | V6_F lots | Capital share | P&L | P&L share | P&L per capital-day |
|---|---:|---:|---:|---:|---:|
| S1 | 106 | 23.09% | 0.3809 | 21.6% | 0.001269 |
| S2 | 472 | 38.45% | 0.4934 | 28.0% | 0.000987 |
| S4 | 555 | 38.45% | 0.8870 | 50.4% | 0.001774 |

S4 produced more P&L per capital-day than S2 on the combined book. That is a capital-efficiency difference inside V6_F. It is not, by itself, evidence that a larger S4 allocation would raise portfolio Sharpe.

## Standalone books

| Sleeve | Lots | Net Sharpe | CAGR | Max DD |
|---|---:|---:|---:|---:|
| S1 | 160 | 0.6907 | 3.99% | -12.12% |
| S2 | 753 | 0.8421 | 6.19% | -12.05% |
| S4 | 846 | 0.8659 | 7.25% | -14.05% |

Standalone S4 Sharpe is only slightly above standalone S2. Standalone S4 drawdown is worse than the combined book. Pairwise standalone correlations are 0.416 to 0.488, so the sleeves are related equity exposures.

## Marginal contribution

| Dropped sleeve | Remaining Sharpe | Marginal Sharpe of dropped sleeve | Remaining lots |
|---|---:|---:|---:|
| S1 | 1.0098 | 0.0677 | 1,202 |
| S2 | 0.9790 | 0.0985 | 860 |
| S4 | 0.8825 | 0.1950 | 767 |

Removing S4 hurts V6_F Sharpe the most. That supports keeping S4 in the book. It does not show that prioritizing S4 improves the book. The predeclared S4-priority book, V7_B, lowered Sharpe from 1.078 to 1.036.

## Market beta and equity stress

V6_F SPY beta is 0.371 and R-squared is 0.491. About half of daily variance is associated with SPY. Annualized CAPM alpha is 4.29%.

On the 391 sessions when SPY was at least 10% below its closing peak, every standalone sleeve had a negative mean return. S4 had the most negative stress-period Sharpe, about -1.13. S4 is not a defensive sleeve.

## Allocation result

V7_A, the fixed one-third risk budget, printed Sharpe 1.009 and CAGR 5.09% before mix costs. Leaving unused sleeve risk in cash reduced drawdown to -7.96% and also reduced return. V7_B did not improve risk-adjusted returns. S4 stays in the benchmark. No higher S4 allocation is adopted.
