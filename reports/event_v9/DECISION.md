# Event Alpha V9 Decision

Verdict: REJECT

No book is promoted or deployed. No V9 book reached both 1.50 net Sharpe and 10% session CAGR.

V9_0 remains the cash-inclusive research benchmark. V9_1 remains the equity-only cash reference. Neither is eligible for forward shadow review.

| Book | Entries/week | ETF entries | Net Sharpe | Excess Sharpe | CAGR | Max DD | Vol | Physical cash | Deployable cash | 1.5x Sharpe | 2x Sharpe | Delay Sharpe | Expectancy | Strict pass | Minimum-frequency pass |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| V9_0 | 1.981 | 104 | 1.522 | 1.079 | 8.34% | -6.36% | 5.36% | 23.16% | 23.16% | 1.399 | 1.276 | 1.514 | 0.0229 | False | False |
| V9_1 | 1.981 | 0 | 1.182 | 0.918 | 10.78% | -12.42% | 9.00% | 52.76% | 52.76% | 1.060 | 0.939 | 1.173 | 0.0224 | False | False |
| V9_2 | 1.981 | 104 | 1.482 | 1.085 | 9.08% | -7.27% | 5.98% | 32.48% | 32.48% | 1.353 | 1.224 | 1.463 | 0.0225 | False | False |
| V9_3 | 1.981 | 104 | 1.413 | 1.049 | 9.41% | -8.55% | 6.51% | 37.95% | 37.95% | 1.283 | 1.152 | 1.393 | 0.0226 | False | False |
| V9_4 | 1.981 | 104 | 1.513 | 1.078 | 8.45% | -6.36% | 5.46% | 22.48% | 22.48% | 1.392 | 1.271 | 1.510 | 0.0229 | False | False |
| V9_5 | 1.955 | 269 | 1.096 | 0.798 | 8.77% | -12.14% | 7.96% | 25.49% | 25.49% | 0.940 | 0.783 | 1.160 | 0.0208 | False | False |
| V9_6 | 1.955 | 269 | 1.149 | 0.838 | 8.84% | -12.47% | 7.63% | 40.96% | 40.96% | 1.004 | 0.859 | 1.181 | 0.0208 | False | False |

Strict pass requires every frozen gate and the 1.50 to 2.00 frequency band. Minimum-frequency pass requires every frozen gate with the 1.50 weekly minimum. Every book fails at least one return gate.

## Required answers

1. Did the original cash proxy understate available cash? Yes. The proxy averaged 1.23% while physical cash averaged 23.16% on investable sessions.
2. By how much on average? 21.92% of NAV. The proxy understated cash on all 2752 investable sessions.
3. Did corrected ETF accounting change the benchmark? The share-account risk input reproduced V81_1 and V9_0 exactly. The constant-weight diagnostic changed Sharpe from 1.521935 to 1.522413 and CAGR from 8.3376% to 8.3398%.
4. Did funding attribution reproduce 1133 entries? Yes for V9_0 through V9_4. V9_5 and V9_6 funded 1118 events because 15 events had zero applied notional when covariance coverage was insufficient.
5. Which strategy achieved the highest CAGR? V9_1, at 10.78%.
6. Which strategy achieved the highest Sharpe? V9_0, at 1.522.
7. Which strategy achieved the highest excess Sharpe? V9_2, at 1.085.
8. Which strategy achieved the best Calmar ratio? V9_4, at 1.329.
9. Did 60/40 outperform the original equal-risk mix? V9_2 raised CAGR from 8.34% to 9.08% and excess Sharpe from 1.079 to 1.085, and lowered conventional Sharpe from 1.522 to 1.482. The 20-session CAGR interval versus V9_0 was [-0.66%, +2.15%], which includes zero.
10. Did 70/30 outperform the original equal-risk mix? V9_3 raised CAGR to 9.41% and lowered Sharpe to 1.413. It did not beat V9_0 on the joint gates.
11. Did the equity-priority defensive overlay work? No. V9_5 Sharpe was 1.096 and CAGR was 8.77%. V9_6 Sharpe was 1.149 and CAGR was 8.84%. Both were below the equity-only CAGR and below the combined Sharpe. The V9_5 Sharpe interval versus V9_0 was entirely negative.
12. Did actual cash deployment outperform the legacy proxy? V9_4 CAGR was 8.45%, versus 8.41% for the corrected legacy-proxy book V81_3. Sharpe was 1.513 versus 1.514. The CAGR difference versus V9_0 was not separated from zero.
13. Did additional turnover eliminate the improvement? Physical idle deployment added about $215 of fees versus V9_0. Turnover did not create a gate pass, and it did not erase the small CAGR difference. The difference itself was not statistically established.
14. Did any book achieve CAGR >= 10%? Yes. Only V9_1.
15. Did any book achieve Sharpe >= 1.50? Yes. V9_0 and V9_4.
16. Did any book achieve both simultaneously? No.
17. Did any book pass every frozen gate? No.
18. Did improvements survive date-added filtering? No book reached both gates after the filter. V9_1 CAGR fell from 10.78% to 9.46%. V9_0 Sharpe fell from 1.522 to 1.436. V9_2 CAGR fell from 9.08% to 8.28%. The filtered case is still a survivor-universe sensitivity test.
19. Are improvements statistically credible? The 60/40 and 70/30 CAGR gains versus V9_0 have intervals that include zero. V9_4 is not separated from V9_0. V9_5 and V9_6 are separated from V9_0 on Sharpe in the adverse direction. Multiple books were inspected on one retrospective sample.
20. Is forward shadow review justified? No.
21. What is the largest remaining limitation? The 121-name equity universe is still a survivor list. Full historical membership and delisting returns remain DATA_BLOCKED. Date-added filtering already removes the equity-only 10% CAGR result.

## Allocation research stop

No V9 book reached both 1.50 Sharpe and 10% session CAGR. Portfolio-allocation research on the existing signals is frozen. The next requirement is an independent economic alpha source, such as point-in-time financial-statement changes, earnings quality, or guidance revisions, together with a complete historical universe and delisting returns.

Full historical membership: DATA_BLOCKED.

Nothing was pushed, merged, or deployed.
