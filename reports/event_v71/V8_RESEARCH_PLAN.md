# V8 research plan

V8 is not launched by this report.

## Largest remaining limitation

The largest remaining limitation is insufficient underlying signal quality, item C. V71_4 Sharpe is 1.446 after accounting corrections, still below 1.50, and CAGR is 7.90%, below 10%. Idle cash is material, but removing the intermediate volatility scale raised CAGR only to 8.85% and lowered Sharpe. Accounting error is no longer the leading explanation of the missed gates. Survivorship bias remains unresolved and can overstate the equity sleeve.

## Hypothesis 1 — Point-in-time membership

1. Economic rationale: the current universe omits former members and can inflate event-study returns.
2. Required data: historical index membership and delisting returns.
3. Availability: partial free sources exist; complete point-in-time membership is usually paid.
4. Causal signal: keep S1, S2, and S4 unchanged, and restrict eligibility to names that were members on the signal date.
5. Holding period: unchanged, 20 or 60 sessions.
6. Position sizing: unchanged caps and the V71_4 account.
7. Cost model: 15 bps equity, 5 bps ETF.
8. Correlation hypothesis: lower equity Sharpe if survivorship is material.
9. Rejection: if the corrected universe still misses the frozen gates, do not retune signals on that universe.
10. Overfitting risk: rebuilding the universe after seeing which names helped.

## Hypothesis 2 — Broader defensive trend sleeve

1. Economic rationale: five ETFs leave the defensive sleeve concentrated in duration, gold, commodities, and the dollar.
2. Required data: adjusted histories for a predeclared liquid ETF set, with the same warm-up rule.
3. Availability: free daily prices are available; corporate-action quality must be audited.
4. Causal signal: 126-session momentum and 63-session lagged volatility, weekly decision, next open. The universe is frozen before results.
5. Holding period: weekly, with drift between rebalances.
6. Position sizing: inverse volatility inside the sleeve, then the V71_4 portfolio account.
7. Cost model: 5 bps per side.
8. Correlation hypothesis: correlation with the equity event book remains near zero.
9. Rejection: if combination Sharpe and CAGR do not both improve versus V71_4 on a paired interval, reject the sleeve.
10. Overfitting risk: adding ETFs after seeing which assets rescued 2022.

## Hypothesis 3 — Capital use without leverage

1. Economic rationale: V71_4 holds 23% cash mainly because the equity sleeve is scaled before the portfolio scale.
2. Required data: the existing caches and the V71_4 account.
3. Availability: free, already local.
4. Causal signal: unchanged event signals.
5. Holding period: unchanged.
6. Position sizing: one predeclared rule that fills unused equity capacity only with cash or the defensive sleeve, gross exposure at most 100%, no higher volatility target.
7. Cost model: charge the extra reallocation once.
8. Correlation hypothesis: higher deployment raises CAGR more than volatility if the defensive sleeve remains diversifying.
9. Rejection: if CAGR stays below 10% or drawdown magnitude exceeds 15%, reject the rule. Do not raise leverage to force the CAGR gate.
10. Overfitting risk: searching fill rules until CAGR crosses 10%.

None of these hypotheses is assumed to reach Sharpe 1.50.
