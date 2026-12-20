# Event Alpha V6 — Allocation

All figures use funded lots only. Capital-days are the sum of daily applied weights after the 8% volatility scale. Sleeve P&L is the sum of lot contributions in starting-NAV units. Expectancy in the comparison table is mean lot net P&L divided by entry notional. Contribution is mean lot P&L divided by entry NAV. Later volatility resizing affects both measures.

## Per-sleeve capital

| Book | Sleeve | Lots | Capital-days | Capital share | P&L | Mean return on entry notional |
|---|---|---:|---:|---:|---:|---:|
| A_V5A | S1 | 105 | 293.94 | 22.48% | 0.3075 | 6.14% |
| A_V5A | S2 earnings | 533 | 539.63 | 41.26% | 0.4600 | 1.54% |
| A_V5A | S4 | 530 | 474.25 | 36.26% | 0.7930 | 1.85% |
| C_percentile | S1 | 91 | 260.89 | 20.09% | 0.2811 | 6.36% |
| C_percentile | S2 earnings | 578 | 580.82 | 44.73% | 0.4071 | 1.31% |
| C_percentile | S4 | 506 | 456.69 | 35.17% | 0.8497 | 2.03% |
| D_S1_only_expansion | S1 | 249 | 672.37 | 48.13% | 0.5203 | 4.90% |
| D_S1_only_expansion | S2 earnings | 389 | 381.50 | 27.31% | 0.2703 | 1.15% |
| D_S1_only_expansion | S4 | 384 | 342.98 | 24.55% | 0.4696 | 1.56% |
| E_sector | S1 | 105 | 294.47 | 22.97% | 0.3607 | 6.34% |
| E_sector | S2 earnings | 494 | 502.00 | 39.16% | 0.4395 | 1.34% |
| E_sector | S4 | 543 | 485.33 | 37.86% | 0.8190 | 2.02% |
| F_sector_vol | S1 | 106 | 300.18 | 23.09% | 0.3809 | 7.31% |
| F_sector_vol | S2 earnings | 472 | 499.89 | 38.45% | 0.4934 | 1.28% |
| F_sector_vol | S4 | 555 | 499.88 | 38.45% | 0.8870 | 2.10% |
| B_refresh_gap | S1 | 116 | 348.94 | 28.93% | 0.3419 | 5.78% |
| B_refresh_gap | S2 gap | 341 | 342.77 | 28.42% | 0.3381 | 1.45% |
| B_refresh_gap | S4 | 580 | 514.54 | 42.66% | 0.9374 | 1.89% |
| anchor | S1 | 111 | 332.83 | 27.69% | 0.3243 | 5.82% |
| anchor | S2 gap | 344 | 346.00 | 28.79% | 0.3130 | 1.36% |
| anchor | S4 | 588 | 522.96 | 43.52% | 0.8959 | 1.78% |

S4 remains the largest P&L sleeve on the 121-name earnings books. S1 has the highest return on entry notional and the longest hold, so it consumes capital for more sessions per lot.

## Funded versus rejected candidates

| Book | Candidates | Funded | Capacity rejects | Duplicate skips | Bad entry opens | Late entries | Multi-sleeve entry days |
|---|---:|---:|---:|---:|---:|---:|---:|
| anchor | 1,842 | 1,043 | 792 | 0 | 0 | 7 | 146 |
| B_refresh_gap | 1,847 | 1,037 | 803 | 0 | 0 | 7 | 149 |
| A_V5A | 2,855 | 1,168 | 1,680 | 0 | 0 | 7 | 263 |
| C_percentile | 2,855 | 1,175 | 1,673 | 0 | 0 | 7 | 263 |
| D_S1_only_expansion | 3,207 | 1,022 | 2,178 | 0 | 0 | 7 | 387 |
| E_sector | 2,553 | 1,142 | 1,404 | 0 | 0 | 7 | 247 |
| F_sector_vol | 2,444 | 1,133 | 1,304 | 0 | 0 | 7 | 234 |

V5_A still rejects 1,680 candidates for capacity. The book is slot-constrained. Changing the sort order changes who gets the scarce slots.

## Percentile ranking versus V5_A

Candidate identities are identical. Every score changed because raw sleeve scores were replaced by within-sleeve percentiles. Ranking used only earlier signal dates, including candidates that were later rejected. The first 20 scores in a sleeve received 0.5. Ties used the midrank. Same-day scores were inserted only after the day was ranked.

Funded identity changes versus `A_V5A`: 81 added and 74 dropped. Funded S2 lots rose from 533 to 578. Adds were 59 S2 and 22 S4. Drops were 46 S4, 14 S1, and 14 S2. Capacity rejects fell from 1,680 to 1,673. Multi-sleeve entry days stayed at 263.

An earlier unpublished diagnostic on the V5 ledger counted 80 adds, 73 drops, and S2 moving from 533 to 578. This run differs by one add and one drop. The frozen V6 ranker uses the candidate history, the 20-observation neutral warm-up, and midrank ties. Those choices can move one marginal slot without changing the S2 count.

Percentile ranking did not raise net Sharpe. `C_percentile` printed 0.9896 versus 0.9979 for `A_V5A`.

## S1-only expansion

`D_S1_only_expansion` kept every core V5_A candidate and added 352 incremental S1 candidates from names outside the 121-name panel. Isolation checks passed: extra candidates were S1 only, and core candidates matched `A_V5A`.

Funded incremental S1 lots: 162. Incremental capital-days: 446.17. Incremental P&L: +0.3081 starting-NAV units. Displaced core lots: 388, of which 182 were S2, 178 were S4, and 28 were core S1. Displaced core P&L on the V5_A book: +0.5322. The added S1 names made money and still reduced portfolio Sharpe from 0.9979 to 0.8673 because they displaced a larger set of core trades and cut funded entries from 1,168 to 1,022.

## Earnings filters

`E_sector` kept S1 and S4 unchanged and retained 1,294 of 1,596 post-cooldown S2 candidates. `F_sector_vol` retained 1,185 of 1,596. Both filters are subsets of the V5_A earnings candidates. Neither changed another sleeve's candidate list. Funded counts can still change in S1 and S4 because fewer S2 candidates compete for slots.

## Overlaps, rolls, and liquidation

Same-ticker overlaps are pairs of funded lots in the same name whose holding windows intersect. A roll is a new lot in the same ticker entering on the prior lot's exit date.

| Book | Overlaps | Rolls | Lots still open into the final bar |
|---|---:|---:|---:|
| anchor | 2 | 20 | 12 |
| B_refresh_gap | 0 | 21 | 11 |
| A_V5A | 1 | 18 | 11 |
| C_percentile | 0 | 15 | 11 |
| D_S1_only_expansion | 1 | 17 | 11 |
| E_sector | 1 | 20 | 11 |
| F_sector_vol | 1 | 19 | 11 |

The replay liquidates any lot still open on the final session. Those final exits are included in the daily path and in the lot ledger.
