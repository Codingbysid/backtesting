# Event Alpha — Post-V7.1 Review Decision

Date: 2026-12-21  
Reviewed commit: `01ac2792fc5c4b8e3db5316a5738f978673684a4`  
Branch reviewed: `research/event-alpha-v7-1-accounting`  
Prior research verdict: `CONTINUE_RESEARCH` (retained)

## Verdict

**Proceed to V7.2 corrections, then controlled V8 research.**

Do not deploy. Do not change CCFA, production V1, AWS infrastructure, shadow accounts or paper databases. Do not merge into `main`.

Keep the frozen performance targets unchanged.

| Gate | Target |
|---|---|
| Net Sharpe | ≥ 1.50 |
| CAGR | ≥ 10% |
| Stretch CAGR | ≥ 15% |
| Maximum drawdown magnitude | ≤ 15% |
| Equity-event entries per ISO week | ≥ 1.50; preferred 1.50–2.00 |
| Net expectancy | Positive under a valid definition |
| 1.5× cost Sharpe | Positive |

## Benchmarks to preserve

| Role | Book | Status |
|---|---|---|
| Zero-yield corrected combination | V71_4 | Frozen reference |
| Cash-inclusive corrected combination | V71_5 | Frozen reference |
| Nested-risk diagnostic | V71_6 | Diagnostic only; not adopted |

V71_5 conventional Sharpe of 1.523 is acknowledged. Its excess Sharpe of 1.073 and CAGR of 8.34% still miss the full gate set. The CAGR gap to the 10% target is 1.66 percentage points. Recent 2025–2026 Sharpe is informative and already contaminated by research inspection; it is not an untouched holdout.

## Agreed findings from the review

1. V7.1 is the strongest Event Alpha iteration to date. Portfolio construction and diversification improved materially.
2. Part of the Sharpe improvement reflects accounting corrections and cash interest, not only new alpha.
3. V71_4 / V71_5 remain underinvested relative to the 8% volatility target: realized volatility about 5.36%, average cash about 23%.
4. V71_6 shows that merely deploying more capital raises CAGR while lowering Sharpe and deepening drawdown. Capital-efficiency work must improve return per unit of risk, not just fill cash.
5. Paired bootstrap intervals for V71_4 and V71_5 versus V71_0 still include zero. Cash-inclusive books must be compared under consistent risk-free assumptions.
6. Survivorship bias in the equity universe remains unresolved and is the highest V8 research priority.

## Phase 0 — V7.2 final corrections

Resolve these issues before any V8 signal or universe expansion is evaluated. Freeze the corrected V7.2 benchmark after they pass.

### Required corrections

1. **Consistent excess Sharpe**  
   Compute conventional net Sharpe and excess Sharpe for every book against the same historical risk-free series, whether or not idle cash earns interest in that book.

2. **Ledger-derived equity frequency**  
   Derive funded equity-event counts for combined books from the actual transaction and allocation ledgers. Do not hardcode the V71_0 count of 1,133. The count may still reconcile to 1,133; the runner must demonstrate that independently.

3. **Treasury day-count convention**  
   Align cash accrual and risk-free benchmarking with the US Treasury coupon-equivalent convention: 365- or 366-day year, not 360. Apply the same convention to interest credits and excess-return denominators. Retain the 50 bp haircut and zero floor unless the frozen protocol is amended first.

4. **Separate calendar CAGR**  
   Keep trading-session CAGR labeled as such. Calendar CAGR must use elapsed calendar time, not `len(returns) / 252`.

5. **Expectancy gate semantics**  
   Preserve the positive-expectancy requirement. Distinguish `unavailable` from `failed`. Establish a valid funded-event attribution method for combined books so a future qualifying portfolio is not rejected solely because aggregate expectancy is undefined.

### V7.2 non-goals

- No new signals.
- No threshold sweeps.
- No leverage increase to force the CAGR gate.
- No changes to V6 or V7 source that alter historical published numbers.
- No promotion of residual reversal.

## Phase 1 — V8 point-in-time universe

Highest research priority after V7.2.

Investigate historical S&P 500 constituents, removals, delistings, sector classifications, identifier changes, point-in-time liquidity eligibility, and delisting returns. If reliable free data cannot be obtained, mark the work `DATA_BLOCKED` and document the limitation. Do not silently continue with a contemporary survivor universe as if it were point-in-time.

## Phase 2 — Broader defensive diversification

Test one predeclared broader liquid ETF universe. Keep the frozen 126-session momentum and 63-session volatility parameters. Measure redundancy. Avoid concentrating capital in highly correlated instruments. Candidate additions remain subject to historical data quality and liquidity: SHY, TIP, SLV, energy and agricultural baskets, additional currency exposures, EFA, EEM, VNQ.

## Phase 3 — Capital efficiency

Test a small predeclared set only:

- Existing equal-risk allocation.
- Correlation-aware risk allocation.
- Deployment of otherwise idle capital into eligible defensive positions.
- Historical cash interest applied consistently to all relevant books.

Maintain the no-leverage constraint. Reject any rule that reaches CAGR 10% only by raising leverage or relaxing drawdown.

## Phase 4 — Independent validation

Require the same cost and delay stress tests, paired circular block bootstrap, walk-forward diagnostics, and data-quality audits used in V7.1. Compare cash-inclusive books against cash-adjusted benchmarks under identical rate assumptions.

## Production posture

| Action | Allowed |
|---|---|
| Local V7.2 / V8 research branches | Yes |
| Commit and push research branches when requested | Yes |
| Merge to `main` | No |
| Live deployment | No |
| CCFA changes | No |
| Production V1 / AWS / shadow / paper DB changes | No |

## Summary

The V7.1 `CONTINUE_RESEARCH` verdict stands. The next work is correction, then controlled expansion: first close the accounting and metric inconsistencies in V7.2, then attack survivorship, defensive breadth and capital efficiency in V8 without manufacturing performance or relaxing the frozen gates.
