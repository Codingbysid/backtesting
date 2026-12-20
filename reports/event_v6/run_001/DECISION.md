# Event Alpha V6 — Decision

**Verdict:** `NO_BOOK_MEETS_FROZEN_GATES`

No book is promoted. No prospective shadow test is justified by these results. All figures are retrospective. The 2025–2026 slice has already been examined and is not untouched out-of-sample evidence.

## Reconciliation

`anchor` reproduced V5_0: 1,043 funded entries, 572 weeks, net Sharpe 0.9888525744, CAGR 0.0888078659, max drawdown -0.1122821334.

`A_V5A` reproduced V5_A: 1,168 funded entries, 572 weeks, net Sharpe 0.9979024115, CAGR 0.0898733799, max drawdown -0.1333831128.

Drawdown uses NAV starting at 1 and the running peak, including any loss from starting capital. Published V5 drawdowns match this definition within the frozen tolerance. S1 and S4 generator signatures matched the V4/V5 controls, so no bridge book was required.

Commands:

```bash
python -m pytest -q tests/event_alpha/test_v5_alpha.py event_v6
python -m event_v6.run --out outputs/event_v6/run_001
python -m pytest -q
```

Results: 10 passed on the V5/V6 subset after the float32 reconstruction fix; 100 passed on the full repository suite. No tests were skipped.

## Gate table

Unrounded metrics. Frequency band is 1.50 to 2.00 funded entries per ISO week. Minimum frequency is at least 1.50. Sharpe target is 1.50. CAGR target is 10%, stretch 15%. Drawdown magnitude limit is 15%. Extra checks are positive expectancy and positive Sharpe at 1.5× costs.

| Book | Entries/week | In band | Min 1.50 | Net Sharpe | CAGR | Max DD | Expectancy | 1.5× Sharpe | Strict pass | Minimum-frequency pass |
|---|---:|---|---|---:|---:|---:|---:|---:|---|---|
| anchor | 1.8234 | yes | yes | 0.9889 | 8.881% | -11.228% | 207.32 bp | 0.8805 | no | no |
| B_refresh_gap | 1.8129 | yes | yes | 1.0222 | 9.207% | -11.228% | 218.12 bp | 0.9144 | no | no |
| A_V5A | 2.0420 | no | yes | 0.9979 | 8.987% | -13.338% | 209.36 bp | 0.8785 | no | no |
| C_percentile | 2.0542 | no | yes | 0.9896 | 8.899% | -13.497% | 201.04 bp | 0.8688 | no | no |
| D_S1_only_expansion | 1.7867 | yes | yes | 0.8673 | 7.750% | -12.198% | 221.88 bp | 0.7563 | no | no |
| E_sector | 1.9965 | yes | yes | 1.0186 | 9.214% | -13.051% | 212.35 bp | 0.9009 | no | no |
| F_sector_vol | 1.9808 | yes | yes | 1.0775 | 9.743% | -13.064% | 224.85 bp | 0.9585 | no | no |

Every book fails net Sharpe 1.50 and CAGR 10%. Every book passes the 15% drawdown limit, positive expectancy, and positive 1.5× cost Sharpe. `A_V5A` and `C_percentile` meet the minimum frequency and miss the preferred band because they trade slightly more than 2.00 times per week. That frequency miss is reported separately and is not the reason those books fail.

## Cost, delay, and recent slice

| Book | 2× cost Sharpe | One-session delay Sharpe | 2025–26 Sharpe | Longest zero-entry drought, weeks |
|---|---:|---:|---:|---:|
| anchor | 0.7722 | 1.0166 | 0.9155 | 7 |
| B_refresh_gap | 0.8065 | 1.0375 | 1.0991 | 7 |
| A_V5A | 0.7591 | 0.9389 | 1.1585 | 3 |
| C_percentile | 0.7480 | 0.9097 | 1.2668 | 3 |
| D_S1_only_expansion | 0.6453 | 0.7963 | 0.7910 | 3 |
| E_sector | 0.7832 | 1.0057 | 1.2590 | 3 |
| F_sector_vol | 0.8395 | 1.0680 | 1.4254 | 3 |

## Annual results

Complete sample years are 2016 through 2025. 2016 starts on 2016-01-04. 2026 runs through 2026-12-14 and is partial. A yearly count is not a CAGR floor.

| Book | Years with return ≥ 10% | Years with return ≥ 15% | 2018 return | 2022 return |
|---|---:|---:|---:|---:|
| anchor | 6 / 10 | 4 / 10 | -7.20% | -3.97% |
| B_refresh_gap | 6 / 10 | 4 / 10 | -7.20% | -3.97% |
| A_V5A | 5 / 10 | 3 / 10 | -9.07% | -3.50% |
| C_percentile | 5 / 10 | 3 / 10 | -9.21% | -3.08% |
| D_S1_only_expansion | 5 / 10 | 2 / 10 | -3.06% | -6.18% |
| E_sector | 6 / 10 | 2 / 10 | -8.42% | -5.41% |
| F_sector_vol | 6 / 10 | 3 / 10 | -9.49% | -3.69% |

`A_V5A` 2025 return was 9.996%, below 10%. Full yearly returns are in `yearly.csv`.

## Paired Sharpe differences

Exploratory paired circular block bootstrap, 2,000 draws of 20 sessions, seed 42. Intervals are unadjusted for multiple tests.

| Book | Reference | Delta Sharpe | 95% interval | Zero inside |
|---|---|---:|---|---|
| B_refresh_gap | anchor | +0.0334 | [-0.0182, 0.0946] | yes |
| A_V5A | B_refresh_gap | -0.0243 | [-0.2727, 0.2186] | yes |
| C_percentile | A_V5A | -0.0083 | [-0.1075, 0.0934] | yes |
| D_S1_only_expansion | A_V5A | -0.1306 | [-0.3959, 0.1290] | yes |
| E_sector | A_V5A | +0.0207 | [-0.0910, 0.1367] | yes |
| F_sector_vol | A_V5A | +0.0796 | [-0.0441, 0.2102] | yes |

## Ex-best-five sensitivity

The five funded lots with the largest starting-NAV P&L were removed from the daily path. Weights were frozen. This is a sensitivity check, not a selection rule.

| Book | Base Sharpe | Ex-best-five Sharpe | Base CAGR | Ex-best-five CAGR |
|---|---:|---:|---:|---:|
| A_V5A | 0.9979 | 0.8971 | 8.987% | 7.891% |
| B_refresh_gap | 1.0222 | 0.9129 | 9.207% | 8.048% |
| C_percentile | 0.9896 | 0.8834 | 8.899% | 7.755% |
| E_sector | 1.0186 | 0.9074 | 9.214% | 8.012% |
| F_sector_vol | 1.0775 | 0.9696 | 9.743% | 8.550% |

`F_sector_vol` remains the highest Sharpe after this removal and still misses both the Sharpe and CAGR gates.

## Required answers

1. Did percentile ranking improve net Sharpe? No. `C_percentile` Sharpe is 0.9896 versus 0.9979 for `A_V5A`. The paired interval includes zero.
2. Did refreshed Form 4 improve performance independently? Point estimates improved versus the anchor: Sharpe 1.0222 versus 0.9889, CAGR 9.207% versus 8.881%. The paired interval includes zero, so the improvement is not statistically established.
3. Did earnings confirmation add value over the gap control? Not on full-sample Sharpe. Replacing the gap sleeve with the raw earnings reaction lowered Sharpe from 1.0222 to 0.9979 and raised frequency from 1.813 to 2.042 per week. The paired interval includes zero. Earnings did raise the already-examined 2025–26 Sharpe from 1.099 to 1.158.
4. Did expanding S1 justify its additional capital usage? No. Incremental S1 lots earned +0.308 starting-NAV units and displaced 388 core lots that had earned +0.532 on V5_A. Sharpe fell to 0.8673 and funded entries fell to 1.787 per week.
5. Which earnings filter improved risk-adjusted returns? The volatility-adjusted sector filter. `F_sector_vol` Sharpe is 1.0775 versus 1.0186 for the fixed 2-point sector filter and 0.9979 for unfiltered V5_A. Both filter intervals versus V5_A include zero.
6. Which book generated the highest sustainable CAGR? `F_sector_vol` at 9.743%. That is the highest CAGR in this set and still below the 10% gate. It is not a promotion.
7. Which book passed every performance gate? None.
8. Are improvements statistically credible? No paired 95% interval excludes zero. The F versus A point estimate is the largest positive Sharpe difference, and zero remains inside the interval.
9. Should we proceed to forward shadow testing? No. No book meets the frozen gates, and the best selection change is not statistically separated from V5_A.
10. What should V7 investigate if nothing passes? An economically independent return source. Selection and capital-allocation changes moved the best Sharpe from 0.998 to 1.078 and the best CAGR from 8.99% to 9.74%. That does not close the gap to Sharpe 1.50 or CAGR 10%. Further work on the same three sleeves, the same 8% volatility target, and the same capacity constraints is unlikely to reach the frozen gates. Do not increase leverage to manufacture the missing return.

## What to keep and what to reject

Keep the reconciled V5_A and V5_0 controls as the research baseline. Keep `F_sector_vol` as the strongest rejected selection variant, not as a candidate.

Reject percentile ranking as a Sharpe improvement on this sample. Reject S1-only universe expansion. Reject the claim that raw earnings confirmation beat the refreshed gap control on full-sample Sharpe. Reject any promotion, leverage increase, or silent gate change.

## Protected scope

Git status shows only untracked V6 files: `Cursor_V6.md`, `Event_Alpha_V6.zip`, `event_v6/`, and `reports/event_v6/`. No V1, AWS, CCFA, shadow, V5 source, or cache file was modified. Nothing was committed or pushed.
