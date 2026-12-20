# Event Alpha V7 — Decision

**Verdict:** `NO_BOOK_MEETS_FROZEN_GATES`

No book is promoted. A prospective shadow test is not justified. All results are retrospective. The 2025-2026 period has already been examined.

## Reconciliation

V6_F reproduced: 1,133 funded entries, 572 weeks, 1.980769 per week, Sharpe 1.07751726995, CAGR 0.09743231249, drawdown -0.13063836390, 1.5x Sharpe 0.95854632826.

V7_0, the early-close timestamp correction, matched those funded results. One unfunded candidate changed.

The protocol was committed locally at `8e7af87` before candidate books were evaluated.

## Comparison

Decision metrics for V7_D and V7_F include combination-mix costs. Other books use the runner output.

| Book | Equity entries/week | ETF entries | Sharpe | CAGR | Max DD | 1.5x Sharpe | Corr vs V7_0 | All gates |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| V7_0 | 1.981 | 0 | 1.078 | 9.74% | -13.06% | 0.959 | 1.000 | no |
| V7_A | see note | 0 | 1.009 | 5.09% | -7.96% | 0.911 | 0.868 | no |
| V7_B | 2.002 | 0 | 1.036 | 9.32% | -13.24% | 0.917 | 0.995 | no |
| V7_C | 0 | 101 | 0.793 | 5.64% | -11.45% | 0.757 | 0.007 | no |
| V7_D | 1.981 | 101 | 1.314 | 7.10% | -6.59% | 1.181 | 0.681 | no |
| V7_E | 5.205 | 0 | -1.608 | -4.94% | -43.38% | -2.471 | 0.066 | no |
| V7_F | 1.981 plus V7_E | 0 | -0.491 | -1.74% | -23.04% | negative | 0.712 | no |

V7_A equity frequency is not the single-book rate. It combines three standalone sleeve books. The 1.981 figure in the runner output is the V7_0 rate and is not V7_A's own entry count. Standalone sleeve entries were S1 160, S2 753, and S4 846.

Every candidate fails Sharpe 1.50 and CAGR 10%. V7_D is the only book that improves Sharpe versus V7_0, and its CAGR falls from 9.74% to 7.10%. V7_B misses the preferred frequency band at 2.002 per week and lowers Sharpe. V7_C has near-zero correlation with V7_0, 0.007, and a positive 2018 and 2022, but its own Sharpe and CAGR are below the benchmark. V7_E is worse than S3 and similar to negative random controls.

V7_0 still has 22.55% zero-entry weeks. V7_B zero-week share is 21.68%. V7_E zero-week share is 8.74%, with a 34-week drought in the runner output. Frequency was not manufactured from rebalances.

## Required answers

1. Does the corrected V6 benchmark still reproduce? Yes. V7_0 matches V6_F on funded entries, Sharpe, CAGR, drawdown, and 1.5x Sharpe.
2. How much historical performance is market beta? V7_0 SPY beta is 0.371 and R-squared is 0.491. Annualized alpha is 4.29%. A substantial share of variance is equity-market exposure, and the residual alpha is not large enough to reach the Sharpe gate.
3. Is S4 genuinely more capital-efficient? Inside V6_F, yes on P&L per capital-day: 0.001774 versus 0.000987 for S2. Standalone S4 Sharpe is only 0.866 versus 0.842 for S2, and S4 has the worse standalone drawdown. The efficiency gap does not justify a larger S4 allocation. V7_B reduced Sharpe.
4. Which independent strategy has the lowest correlation? V7_C, correlation 0.007 with V7_0. V7_E correlation is 0.066, but V7_E loses money.
5. Which strategy improves drawdown during equity stress? V7_C was positive in 2018 and 2022, when V7_0 was negative. Costed V7_D max drawdown is -6.59% versus -13.06% for V7_0. V7_C is the defensive source. It does not raise CAGR.
6. Did any combined book reach Sharpe 1.50? No. Costed V7_D is the highest at 1.314.
7. Did any combined book reach CAGR 10%? No. Costed V7_D CAGR is 7.10%.
8. Did any book meet every frozen target? No.
9. Are the results statistically credible? The V7_D Sharpe difference versus V7_0 is +0.236, and the 20-session interval is [-0.217, 0.702]. Zero is inside. V7_E and V7_F are reliably worse than V7_0. The defensive correlation is a sample fact, not a passed performance gate.
10. Is a prospective shadow test justified? No. No book meets the frozen gates, and the best Sharpe improvement is not statistically separated from V7_0 and comes with a lower CAGR.

## What to keep and what to reject

Keep V7_0 as the research benchmark. Keep V7_C as a rejected diversifier that did hedge 2018 and 2022 in this sample, not as a candidate.

Reject S4 priority, the cash-heavy sleeve budget, residual reversal, and the residual-reversal combination. Do not increase leverage. Do not start ML. Do not relax the gates.

Survivorship bias remains unresolved. A later cycle should not treat these historical Sharpes as unbiased estimates.

## Scope

V1, AWS, CCFA, paper databases, and V6 source files were not modified. Nothing was pushed. Full repository tests: 106 passed.
