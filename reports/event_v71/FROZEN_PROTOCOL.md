# Event Alpha V7.1 — Frozen Accounting Protocol

Frozen on 2026-12-21 before any corrected V7.1 performance was computed.

## Revision and branch

- Base branch: `research/event-alpha-v7-diversification`
- Base commit: `379dc2af35b3e61f2fd9ec0320e76acab95d3cfb`
- Working branch: `research/event-alpha-v7-1-accounting`
- V6 and V7 source files and reports are preserved unchanged.

## Historical cache hashes

| File | SHA256 |
|---|---|
| `outputs/event_alpha/ohlcv_2016_2026.parquet` | `7517942a30d79f4d1ed33911611b21e3a06fe245ff4f19ad12a6a737071a6ebf` |
| `outputs/event_alpha/sec_form4_purchases_2016_2026.parquet` | `934746fea4fa47f52a57f69b3e21ab16938c6f383a341363bb33a8dab68ba560` |
| `outputs/event_alpha_v5/universe_sp500.csv` | `89bc4ee4de4e2c5794f7face23e2e3818a3ec9ecfae02d5ed9aaa5485f238de5` |
| `outputs/event_alpha_v5/ohlcv_sp500_2016_2026.parquet` | `93e5ca9649f2727cf3f1d5ba816bef04d16fe105256a0b248052229323b91cf7` |
| `outputs/event_alpha_v5/sec_form4_purchases.parquet` | `d76efe605f46c35ab51ae8d69d035b761f42bf50ca9facbd2b9cb6a2642750d1` |
| `outputs/event_alpha_v5/earnings_8k.parquet` | `1496a271624b2418c914b35e4a6fd070dccc0bd1857d2bd0ef53c889f1287d28` |
| `outputs/event_v7/etf_ohlcv.parquet` | `f6dbb4563ef33b259fbf1f737aba16083a26bbf6cdbfe3713a7fdd9b1dfd0dce` |

Caches are read-only. `outputs/` stays out of Git.

## Published V7 facts already known

These are reconciliation targets, not V7.1 results.

- V7_0: 1,133 entries, 572 weeks, 1.9807692307692308 per week, Sharpe 1.0775172699535986, CAGR 0.0974323124861844, drawdown -0.1306383639046271, 1.5x Sharpe 0.958546328258988.
- Original V7 runner V7_D, before mix costs: Sharpe about 1.360.
- Published V7_D after the unpublished mix-cost overlay: Sharpe 1.313909, CAGR 0.071038, drawdown -0.065883, 1.5x Sharpe 1.181421.

The overlay was not committed as repository code. It was an inline calculation after the V7 runner finished. The formula charged 15 bps on the absolute change in the equity allocation weight and 5 bps on the absolute change in the defensive allocation weight, applied to already-net component returns. A local artifact `outputs/event_v7/run_001/V7_D_costed_daily.csv` may exist and will be compared, not treated as source code.

## Existing strategy definitions

- S1: Form 4 insider clusters, 60-session hold.
- S2: 8-K item 2.02 reaction with the V6_F sector-volatility filter, 20-session hold.
- S4: momentum pullback, 20-session hold.
- S5 / V7_C: weekly defensive ETF trend on TLT, IEF, GLD, DBC, UUP. 126-session momentum, 63-session lagged volatility, inverse-vol weights, cash fallback, next-open execution.
- S6 / V7_E: sector-neutral residual reversal, z <= -2, five-session hold.
- V7_0: corrected-timestamp V6_F. Next open, 15 bps per side, 10% name, 30% sector, 15 concurrent, 8% volatility target, no leverage above 1.
- V7_D: equal ex-ante risk combination of V7_0 and V7_C, then an 8% portfolio target.

Evaluation calendar is the 121-name session calendar from 2016-01-04 through 2026-12-14, 572 ISO weeks.

## Transaction costs

- Equity event names: 15 bps per side.
- Defensive ETFs and sector-ETF hedges: 5 bps per side.
- Sector-ETF borrow: 50 bps per year where a short hedge is used.
- Stress: 1.5x and 2.0x those rates.
- Delay: one extra session. Two-session delay is diagnostic only.
- Cash yield is zero in every book except V71_5.

Yahoo prices were downloaded with `auto_adjust=True`. Execution uses those adjusted prices as total-return units. Dividends are not credited a second time. This is not raw executable-price accounting.

## Exact accounting changes to be tested

1. Causal residual-reversal exclusion: block only from the known signal session through five sessions after it. Do not block sessions before a later event.
2. ETF indicator warm-up: compute 126-session momentum and 63-session volatility on the full ETF history before restricting measurement to the evaluation calendar. No 2015 P&L enters the evaluation. Fresh capital at the first evaluation session. The last valid pre-evaluation weekly signal may set the first evaluation execution, and that entry pays cost.
3. Share-based ETF accounting: cash, shares, drifting weights, fees on traded notional, terminal liquidation, invalid held prices raise.
4. Combination costs: legacy overlay is reproduced separately from full underlying accounting. Full accounting nets positions and charges each instrument once. Equity names stay at 15 bps. ETFs stay at 5 bps.
5. Allocation timing: a return labeled by the start of an open-to-open interval is not known at that open. Full accounting uses only returns completed by the decision time and executes at the next permitted open.
6. Expectancy: combined books do not inherit V7_0 expectancy. ETF expectancy is episode-based. If a combined expectancy is not economically defined, it is reported as unavailable.
7. Canonical metrics: one daily net-return series per book feeds every report.
8. Cash yield: FRED DTB3, lagged one session, ACT/360, floored at zero after a 50 bp annual haircut. If the series cannot be obtained, V71_5 is `DATA_BLOCKED`.

## Return-label convention

The equity replay labels the return from open[t] to open[t+1] with date t. That return is known only at the open of t+1. Legacy V7 allocation used `shift(1)` on those labels. Full accounting will lag allocation so that a weight applied to the interval starting at open[t] uses only information available before that open.

## Frozen targets

Unchanged.

- Net Sharpe >= 1.50, zero risk-free rate, for historical reconciliation.
- Excess-return Sharpe is reported separately when cash yield is introduced.
- CAGR >= 10%, stretch 15%.
- Maximum drawdown magnitude <= 15%, including starting capital.
- Equity-event entries >= 1.50 per ISO week. Preferred band 1.50 to 2.00.
- Positive net expectancy under a valid definition.
- Positive Sharpe at 1.5x costs.

Report strict-band and minimum-frequency verdicts separately. ETF rebalances, hedge adjustments, resizing, and partial fills are not equity entries.

## Candidates

| Book | Isolated change |
|---|---|
| V71_0_LEGACY | Reproduce V7_0 |
| V71_1_LEGACY_COMBINATION | Reproduce published V7_D overlay if the formula matches |
| V71_2_WARMUP_ONLY | ETF warm-up only, legacy weight accounting |
| V71_3_ETF_ACCOUNTING | Share-based ETF drift and liquidation, after warm-up |
| V71_4_FULL_ACCOUNTING | Warm-up, share accounting, causal timing, unified costs. Primary corrected combination benchmark |
| V71_5_CASH_YIELD | V71_4 plus historical cash yield |
| V71_6_SINGLE_RISK_LAYER | V71_4 signals and constraints, one portfolio-level 8% target, no intermediate equity vol scale |
| V71_7_CAUSAL_REVERSAL | V7_E with causal event exclusion |
| V71_8_CAUSAL_REVERSAL_COMBINATION | Combination of V71_0 equity and V71_7 |

No additional variants after results.

## Validation

- Strict tolerance for V7_0: absolute Sharpe, CAGR, and drawdown differences <= 1e-9, exact entry count.
- Published rounded V7_D: absolute differences <= 5e-6 on Sharpe, CAGR, and drawdown, matching the six-decimal published figures. If the overlay cannot be reproduced, label `UNREPRODUCED`.
- Paired circular block bootstrap: 5,000 draws, seed 42, blocks 20 and 60.
- Deflated Sharpe reports sensitivity to trial counts 7, 20, and 50 because the full V1-V7 registry is incomplete.
- All 2016-2026 results are retrospective. 2025-2026 is not an untouched holdout.
- Bootstrap positive share is not a p-value.

## Decision labels

`ACCOUNTING_NOT_RECONCILED`, `DATA_BLOCKED`, `REJECT`, `RESEARCH_DIVERSIFIER`, `CONTINUE_RESEARCH`, `ELIGIBLE_FOR_FORWARD_SHADOW_REVIEW`.

Shadow review requires every frozen gate, reconciled accounting, no material look-ahead, and a paired interval excluding zero. It does not authorize deployment.
