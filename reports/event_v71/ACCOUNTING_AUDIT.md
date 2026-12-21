# Accounting audit

## What was wrong

1. V7_C held numeric ETF weights constant between weekly rebalances and did not mark share drift.
2. The ETF loader discarded 2015 history before computing 126-session momentum and 63-session volatility.
3. V7_D and V7_F combination costs were an unpublished overlay, not the research runner.
4. The overlay charged mix turnover on top of sleeve returns that already included sleeve trading costs.
5. V7_D and V7_F copied V7_0 expectancy.
6. Residual reversal blocked sessions before a later event.

## Corrected primary book

V71_4 is the corrected combination benchmark.

- Equity desired holdings come from the reproduced V7_0 replay.
- ETF desired holdings come from warm-up weekly targets.
- Allocation uses an extra lag so a return that completes at the execution open is not used to set that open's allocation.
- Positions are aggregated by instrument.
- Equity names pay 15 bps. Defensive ETFs pay 5 bps.
- Costs are charged once on the physical trade.
- The account starts at $100,000, liquidates on the last evaluation session, and reconciles ending NAV to the daily return series.

Ending NAV from the V71_4 return series is 229,477.15. The account NAV on the last session matches that figure within 1e-8.

## Isolated effects

| Change | Sharpe | CAGR | Max DD |
|---|---:|---:|---:|
| Legacy V7_C, no warm-up | 0.793 | 5.64% | -11.45% |
| Warm-up only, legacy weights | 0.905 | 6.65% | -11.45% |
| Warm-up plus share drift and liquidation | 0.902 | 6.63% | -11.46% |
| Published costed V7_D | 1.314 | 7.10% | -6.59% |
| V71_4 full accounting | 1.446 | 7.90% | -6.47% |

Share drift changed standalone ETF Sharpe by about -0.003 versus the warm-up constant-weight book. Warm-up raised standalone ETF Sharpe by about 0.111 versus legacy V7_C.

V71_4 is not a pure cost restatement of V7_D. It also changes warm-up, drift, allocation timing, and the cost base. The paired comparison with V71_0 is reported separately. Its confidence interval includes zero.

## Limitations

Yahoo prices are adjusted total-return units. Dividends are not credited a second time. This is not raw executable-price accounting with explicit corporate actions.

The last evaluation session has no next open on the 121-name calendar. V71_4 liquidates at that session's open. Legacy books recorded a zero gross return on that session and did not liquidate.

V71_8 combines already-net reversal and equity returns and charges mix costs once. It is not a short-capable physical account.

Combined-book expectancy is unavailable. See EXPECTANCY_AUDIT.md.
