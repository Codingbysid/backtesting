# Decision

Verdict: CONTINUE_RESEARCH

No book is eligible for forward shadow review. The frozen targets are unchanged.

V71_4 is the corrected zero-yield combination. Sharpe 1.446, CAGR 7.90%, drawdown -6.47%, equity entries 1.981 per week. It misses Sharpe 1.50 and CAGR 10%. Combined expectancy is unavailable. The paired Sharpe interval versus V71_0 includes zero.

V71_5 adds historical cash yield. Conventional Sharpe is 1.523, but excess Sharpe is 1.073 and CAGR is 8.34%. Cash yield does not repair the return gate.

V71_6 deploys more capital and still misses both return gates. Its Sharpe is lower than V71_4.

V71_7 and V71_8 remain negative after the look-ahead correction.

Strict frequency-band verdict: fail, because the performance gates fail.
Minimum-frequency verdict: fail, for the same reason.

Shadow review is not justified. Accounting is reconciled for the primary book. The remaining failure is economic, not a missing reproduction of V7.

## Direct answers

1. V7_0 reproduced exactly. The published costed V7_D series was also reproduced.
2. Yes. Published V7_D Sharpe 1.314 is reproducible from the reconstructed overlay.
3. Corrected V7_D, implemented as V71_4, Sharpe is 1.446.
4. Corrected CAGR is 7.90%.
5. Corrected maximum drawdown is -6.47%.
6. ETF share drift changed standalone ETF Sharpe from 0.905 to 0.902.
7. Discarded warm-up history lowered standalone ETF Sharpe from 0.905 to 0.793.
8. The causal mask changed 166 funded reversal trades: 56 legacy-only and 110 causal-only. Candidates rose by 114.
9. The published overlay is a different cost object from the physical account. It reduced uncosted V7_D Sharpe from 1.360 to 1.314. The corrected physical book has a higher Sharpe, 1.446, so the old overlay should not be read as a lower bound on implementable performance. Underlying costs in V71_4 were $21,705 on a $100,000 start.
10. V71_4 realized volatility is 5.36%.
11. Average idle cash is 23.18%.
12. Historical cash yield added about 0.44 percentage points of CAGR.
13. Yes. The equity sleeve is already volatility-scaled, and average equity exposure is 19% against a 41% allocation.
14. No. The single risk layer lowers Sharpe from 1.446 to 1.377.
15. V71_4 is the strongest zero-yield book. V71_0 still has the higher CAGR, 9.74%.
16. Only V71_5 conventional Sharpe exceeds 1.50, and its excess Sharpe does not.
17. No book reached CAGR 10%.
18. No book met every frozen target.
19. Forward shadow testing is not justified.
20. V8 should test point-in-time membership, a broader defensive sleeve under the corrected account, and capital use that does not add leverage. See V8_RESEARCH_PLAN.md.

## Production

V6, V7, CCFA, production V1, AWS files, shadow accounts, and paper databases were not modified. Nothing was pushed.
