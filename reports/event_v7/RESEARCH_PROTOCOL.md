# Event Alpha V7 — Frozen Research Protocol

Frozen on 2026-12-20 before any V7 candidate result was computed.

Base branch: `research/event-alpha-v6-selection` at `64c463968b2c2d3281e4ffdcd16b6bd92b038817`.
Working branch: `research/event-alpha-v7-diversification`.

V6_F is the primary research benchmark. V5_A and V5_0 remain reconciliation controls. V6 source files and V6 reports are not modified.

## Already observed before this freeze

These facts were measured during the Phase 0 and Phase 1 audit. They are not V7 candidate results.

- V6_F reproduced: 1,133 funded entries, 572 ISO weeks, 1.980769 entries/week, net Sharpe 1.077517, CAGR 9.743231%, max drawdown -13.063836%, 1.5x-cost Sharpe 0.958546.
- The XNYS early-close correction changed one V6_F candidate, ABBV on 2024-07-25, and that candidate was not funded. Corrected V6_F matched the reproduced metrics.
- S4 contributed 50.4% of V6_F P&L on 38.45% of capital-days. That fact does not set any V7 allocation parameter.

## Frozen gates

Unchanged from V6. Do not relax a miss into a pass.

- Net Sharpe >= 1.50
- CAGR >= 10%, stretch 15%
- Maximum drawdown magnitude <= 15%, including starting capital
- Average funded equity-event entries >= 1.50 per ISO week
- Preferred frequency band 1.50 to 2.00
- Positive net expectancy
- Positive Sharpe at 1.5x costs

ETF entries and rebalances are reported separately. They do not count toward the equity-event frequency gate. Hedge adjustments, partial fills, and same-position resizing are not entries.

## Timestamp correction

V7 modules recompute SEC signal dates. A filing is available for a session only if acceptance is strictly before that session's actual XNYS close minus 15 minutes. Regular sessions close at 16:00 ET, so the cutoff remains 15:45. Early-close sessions close at 13:00 ET, so the cutoff is 12:45. Missing acceptance timestamps still use the next trading day after the filing date. Earnings timestamps are mapped on the wider V5 calendar, matching V5_A. Evaluation remains on the 121-name calendar ending 2026-12-14.

## Candidates

Each candidate is independent. No parameter is chosen after looking at returns. No winning variants are stacked.

| Book | Definition |
|---|---|
| V7_0 | Corrected V6_F. Same sleeves, F filter, next-open fills, 60/20/20 holds, 15 bps per side, 10/30/15 caps, 8% volatility target. |
| V7_A | Three standalone sleeve books, S1, S2, and S4, each run on the V7_0 candidates with the V6 constraints and its own 8% target. Combined with inverse prior 63-session volatility. Each sleeve may use at most one third of portfolio risk. Unused risk stays in cash. The combination is scaled to an 8% target with no leverage above 1. |
| V7_B | Same V7_0 candidates and constraints. Admission priority is S4, then S1, then S2. Within a sleeve, the original score order is preserved. Aggregate risk rules are unchanged. |
| V7_C | Defensive ETF trend on TLT, IEF, GLD, DBC, UUP. Decision on the last session of each ISO week. Eligible if close[t]/close[t-126] - 1 > 0. Volatility is the standard deviation of the prior 63 close-to-close returns, excluding day t. Weights are proportional to inverse volatility. If none are eligible, the book holds cash. Execution is the next open. ETF cost is 5 bps per side. Cash earns zero. A new ETF entry is a move from zero weight to a positive weight. Weekly weight changes are rebalances, not equity-event entries. |
| V7_D | V7_0 combined with V7_C using equal ex-ante risk from prior 63-session volatility, then scaled to an 8% target with no leverage above 1. |
| V7_E | Sector-neutral residual reversal on the 121-name panel. Trailing 126-session exposure to SPY and the sector ETF uses returns through t-1. Signal is the five-session residual sum divided by prior 63-session residual volatility times sqrt(5). Enter when that z-score is <= -2. Hold five sessions. Skip a ticker for five sessions after an entry. Exclude a five-session window around known V7_0 earnings and insider signal dates. Long leg uses half-size caps: 5% name, 15% sector, 50% gross, 15 concurrent. Each long is hedged with an equal short in the sector ETF. ETF short cost is 5 bps per side plus 50 bps annual borrow. Stock cost remains 15 bps per side. The hedged path is scaled to an 8% target with no leverage above 1. |
| V7_F | V7_0 combined with V7_E using the same equal-risk rule as V7_D. |

S3, the rejected industry-dislocation rule, is a comparison control only. It is not a V7 candidate.

## Costs and data

Equity costs stay 15 bps per side. Defensive ETF and sector-ETF hedge costs are 5 bps per side. Stress tests use 1.5x and 2x those costs. Delay test uses one extra session.

Defensive ETF prices were downloaded from Yahoo into `outputs/event_v7/etf_ohlcv.parquet` and are isolated from the V6 caches. Equity, Form 4, and earnings inputs remain the existing offline caches. No V6 cache is regenerated.

## Robustness, frozen before candidate results

- Base, 1.5x, and 2x costs
- One-session execution delay
- Rolling 12-month and 36-month Sharpe
- Expanding year-end Sharpe, with no fitted parameters
- Paired circular block bootstrap, 5,000 draws, seed 42, block lengths 20 and 60
- Deflated Sharpe with the seven V7 books disclosed as the trial count
- Matched random-entry controls for V7_E: 20 fixed seeds, same event count, same hold, same eligibility dates
- Ex-best-five funded lots where a lot ledger exists
- Ex-best calendar year
- Worst drawdown window
- Correlation in months when SPY's monthly return is negative
- Zero-week share and longest drought

All 2016-2026 results are retrospective. The 2025-2026 period has already been examined.

## Decision rule

A book is not promoted unless every frozen gate passes and the paired interval versus V7_0 excludes zero. Frequency for combined and ETF books is judged on equity-event entries only, and the ETF entry count is shown beside it.
