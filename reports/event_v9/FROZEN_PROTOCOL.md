# Event Alpha V9 — Frozen Portfolio Construction Protocol

Frozen on 2026-12-21 after the V8.1 correction commit `f838159` and before any V9 candidate performance was computed.

## Research question

Can a larger allocation to the existing equity signal retain enough defensive diversification to reach the frozen performance targets?

Underlying equity signals, holding periods, and the five-ETF defensive universe stay frozen. No continuous allocation search is permitted. No book may be added after these results are inspected.

## Frozen gates

- Net Sharpe at least 1.50
- Session CAGR at least 10%, stretch 15%
- Maximum drawdown magnitude at most 15%
- Funded equity-event entries at least 1.50 per ISO week, preferred band 1.50 to 2.00
- Positive funded-event expectancy from that book's own ledger
- Positive Sharpe at 1.5 times execution costs

Conventional Sharpe, excess Sharpe, session CAGR, and calendar CAGR are reported separately.

Controls remain an 8% volatility target, 100% maximum gross exposure, no borrowing, 15 bp equity costs, 5 bp ETF costs, historical Treasury cash yield, 50 bp haircut, zero floor, and point-in-time rates.

## Candidates

| Book | Definition |
|---|---|
| V9_0 | Corrected V81_1 cash-inclusive combination |
| V9_1 | Corrected V81_0 equity-only cash book |
| V9_2 | Equity sleeve budget 60%, defensive sleeve budget 40%, internal sleeve controls preserved, aggregate 8% volatility cap |
| V9_3 | Equity sleeve budget 70%, defensive sleeve budget 30%, internal sleeve controls preserved, aggregate 8% volatility cap |
| V9_4 | Original equal-risk combination with corrected physical idle-capital deployment, matching V81_4 |
| V9_5 | Equity-priority book. Equity events keep their original permitted weights. Remaining deployable cash may enter the eligible five-ETF sleeve. |
| V9_6 | Same rules as V9_5, except at most half of eligible cash is deployed |

Each candidate is scored on the cash-inclusive path. Zero-yield, cost, delay, and haircut stresses are recomputed independently and are not copied from the cash path.

## Budget books

V9_2 and V9_3 multiply the unchanged equity weights by the equity budget and the unchanged ETF targets by the defensive budget. The unscaled mix return uses only completed component returns. Forecast volatility uses a 63-session window, at least 20 observations, and the V7.2 extra-lag convention so the execution open does not observe an unfinished return. The scale is capped at 1. Gross exposure cannot exceed 100%.

## Equity-priority overlay

Equity signals have priority over defensive holdings.

If forecast equity risk already exceeds 8%, the equity book is scaled to the target before any defensive overlay is considered. If covariance coverage is insufficient, the affected name stays in cash and no defensive overlay is added.

Defensive deployment uses instrument-level weights and a lagged regularized covariance matrix on the same instrument basis. The lookback is 126 sessions, at least 63 completed observations are required, and covariance is shrunk 25% toward its diagonal. Missing returns are not filled with zero.

The defensive signal is applied on the weekly execution session. Between weekly decisions the overlay weight is held, and defensive capital is released on any day the equity target requires it. Every release pays ETF turnover costs. Gross exposure and forecast risk are rechecked after costs.

V9_5 may deploy all eligible cash, subject to the risk cap and the gross cap. V9_6 may deploy at most half.

## Date-added sensitivity

Each candidate is repeated on the date-added filtered survivor universe. That case is not described as full point-in-time membership. Full historical membership remains `DATA_BLOCKED` unless complete membership, identifiers, prices, and delisting returns are already available locally. No data will be purchased.

## Comparisons

Paired circular block bootstrap uses 5000 draws, seed 42, and block lengths 20 and 60. Each candidate is compared with both V9_0 and V9_1 under identical cash-yield assumptions. The inspected sample is retrospective. 2025-2026 is not treated as untouched out-of-sample data.

## Verdict labels

ACCOUNTING_NOT_RECONCILED, DATA_BLOCKED, REJECT, RESEARCH_DIVERSIFIER, CONTINUE_RESEARCH, ELIGIBLE_FOR_FORWARD_SHADOW_REVIEW.

No automatic promotion or deployment is authorized. If no book reaches both 1.50 Sharpe and 10% CAGR, portfolio-allocation research stops and the next requirement is an independent alpha source or a complete historical universe.
