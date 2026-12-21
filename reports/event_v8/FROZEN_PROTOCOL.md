# Event Alpha V8 — Frozen Research Protocol

Frozen on 2026-12-21 before any V8 candidate performance was computed.

## Revision

- Base branch: `research/event-alpha-v7-2-final-audit`
- Base commit: `8b88aa8`
- Working branch: `research/event-alpha-v8-independent-research`
- V7.2 benchmarks V72_1 and V72_2 are the zero-yield and cash-inclusive controls.

## Universe and data quality

The equity evaluation universe remains the contemporary 121-name list. That list was not a 2016 point-in-time index.

Data-quality classification: `PARTIAL_POINT_IN_TIME`.

Available free sources:

- Wikipedia current S&P 500 constituents and date-added fields.
- Wikipedia historical addition and removal table, 251 changes from 2016-01-01 through 2026-12-14.
- A third-party daily constituent snapshot that ends on 2019-01-11.
- Existing price caches for the 121-name list and the V5 current-member list.

Missing for a full reconstruction:

- Official historical membership with publication timestamps.
- Stable security identifiers independent of ticker.
- Prices and delisting proceeds for former members that are absent from the caches.
- Historical sector classifications for removed names.
- A complete 2019-2026 daily membership snapshot from the third-party file.

V8_2 applies date-added eligibility to the original 121 names where a date is known. Three names lack a date-added field and stay eligible. This is a survivor-universe sensitivity test.

V8_3, reconstructed historical index expansion, is `DATA_BLOCKED`. It will not be scored as performance.

## Defensive ETF universe

Original: TLT, IEF, GLD, DBC, UUP.

Predeclared additions: SHY, TIP, SLV, EFA, EEM, VNQ, DBA, DBE.

Liquidity screen, frozen before performance: exclude an addition if 2015 median dollar volume is below $5 million. DBE fails that screen and is excluded. All other additions have complete 2015-2026 adjusted prices.

Economic groups after the exclusion:

- Nominal bonds: TLT, IEF, SHY
- Inflation bonds: TIP
- Precious metals: GLD, SLV
- Commodities: DBC, DBA
- Currency: UUP
- International equity: EFA, EEM
- Real estate: VNQ

## Frozen rules

- 126-session momentum, 63-session lagged volatility.
- Weekly ISO decision, next-open execution.
- Share-based self-financing account.
- Warm-up uses pre-evaluation history. No warm-up P&L.
- 8% volatility target. Maximum gross exposure 100%.
- Equity costs 15 bps. ETF costs 5 bps.
- Cash haircut 50 bp. ACT/365-366. Zero floor.
- No leverage increase. No parameter search. No post-result candidate changes.

## Candidates

| Book | Definition |
|---|---|
| V8_0 | V72_1 zero-yield combined benchmark |
| V8_1 | V72_2 cash-inclusive combined benchmark |
| V8_2 | Date-added filter on the original 121 names, survivor sensitivity |
| V8_3 | Historical index expansion, DATA_BLOCKED |
| V8_4 | Broader ETF universe, inverse-vol ETF allocation, equal-risk combination |
| V8_5 | Broader ETF universe, economic-group allocation, equal-risk combination |
| V8_6 | Regularized minimum-variance allocation, original ETF universe |
| V8_7 | Risk-constrained idle-capital deployment, original ETF universe |
| V8_8 | Broader universe, group allocation, equal-risk combination, idle-capital deployment |

Each applicable candidate has a zero-yield version and a cash-inclusive version.

## Allocation equations

Equal-risk: inverse 63-session volatility of completed sleeve returns, extra lag, then 8% scale capped at 1.

Minimum variance: 126 completed observations, minimum 63, 25% diagonal shrinkage, weights clipped to [0.20, 0.80], then 8% scale. Fallback to equal-risk when history is insufficient.

Idle capital: deploy at most 50% of available cash into the current defensive direction, subject to 100% gross and the 8% forecast-risk cap.

## Rejection

Reject a candidate if it fails any frozen gate, if data quality cannot support the claim, or if a paired interval versus the matching V8_0 or V8_1 benchmark includes zero and the economic case is only a retrospective improvement.

## Validation

Paired circular block bootstrap, 5,000 draws, seed 42, blocks 20 and 60. All 2016-2026 results are retrospective. 2025-2026 is not a holdout.

## Prior trials

V1 through V7.2 already inspected this history. V8 trials are not independent of that registry.
