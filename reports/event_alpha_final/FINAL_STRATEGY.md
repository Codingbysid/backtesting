# EVENT_ALPHA_V9_0_FINAL

Strategy version: 1.0.0
Deployment type: FORWARD_PAPER_ONLY
Research reference: V9_0

## Investment hypothesis

A cash-inclusive combination of three frozen equity event sleeves and a five-ETF defensive sleeve, sized by causal equal-risk allocation and an 8% volatility cap, can produce frequent funded equity entries with conventional Sharpe near 1.5 and modest drawdown. Historical CAGR was below 10%. That shortfall is accepted for this paper implementation.

## Equity signals

- S1: Form 4 insider purchase clusters, 60 sessions.
- S2: earnings reaction with sector-volatility filter `sector_excess >= 1.5 * sigma`, 20 sessions.
- S4: momentum pullback, 20 sessions.

The original 121-name survivor universe and sector mappings are unchanged. Unavailable names are recorded, not replaced.

## Defensive sleeve

TLT, IEF, GLD, DBC, UUP. Weekly inverse-volatility trend weights, physical share accounting, and 5 bp one-way costs.

## Equal-risk allocation

Sleeve weights are inverse lagged volatility over 63 sessions, minimum 20 observations, extra lag 1. Combined forecast volatility is capped at 8%. Gross exposure cannot exceed 100%. No leverage and no borrowing. V9_0 `fraction=0.50` does not create a fixed 50/50 capital mix in combination mode.

## Execution, costs, and cash

Decisions use information available before the next eligible XNYS open. Equity costs are 15 bp per side. ETF costs are 5 bp per side. Idle cash earns the point-in-time 13-week Treasury coupon-equivalent rate minus 50 bp, floored at zero, ACT/ACT. Forward paper does not liquidate on the last available data row.

## Historical performance

Retrospective 2016-01-04 through 2026-12-14, $100,000 start, survivor universe:

- 1.981 equity entries/week
- Net Sharpe 1.522
- Excess Sharpe 1.079
- Session CAGR 8.34%
- Max drawdown -6.36%

Original V9 gate verdict: FAIL.

## Known limitations

- Historical survivor-universe bias.
- The historical sample was previously examined.
- Conventional Sharpe is higher than excess Sharpe.
- Results depend on simulated Treasury cash yield.
- Historical CAGR is below 10%.
- Forward performance is unproven.
- Yahoo research prices may be revised.
- SEC filing availability and acceptance timestamps can be delayed.

## Forward evaluation

The paper account starts at $100,000 with no copied positions. Warm-up history is used only for indicators. Events whose eligible session is not after activation are skipped. Forward Sharpe remains INSUFFICIENT_HISTORY until enough settled sessions exist.
