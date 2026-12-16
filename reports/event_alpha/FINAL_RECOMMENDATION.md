# Event Alpha Engine — Final Recommendation

## Verdict: **`ITERATE_OR_EXPAND_UNIVERSE`** (`2/6` Quantitative Targets Cleared)

| Target | Threshold | Observed (`Combined_3_Sleeves`) | Pass |
| --- | --- | ---: | --- |
| Trade Frequency | 2.00–3.00 / ISO week | 4.848 / wk (2773 trades) | False |
| Net Sharpe | >= 1.40 | 0.5313 (Frozen 2025-26: 0.6952) | False |
| Max Drawdown | <= 12.0% | -30.80% | False |
| Positive Net Expectancy | > 0.0 bps | 36.81 bps | True |
| Positive at 1.5x Costs | SR > 0.0 | 0.3209 | True |
| Purged WF Positive Folds | >= 75.0% | 71.4% | False |

## Robustness Checks Summary
- **Block Bootstrap 95% CI:** `[-0.0232, 1.1041]`
- **Deflated Sharpe Ratio (`N=16` trials):** `0.4823`
- **Matched Random-Entry Control (`200` draws):** Median SR `0.4059`, p95 `0.6812`, empirical `p = 0.2400`
- **Ex-Best-3 / Ex-Best-5 Trades Sharpe:** `0.4557` / `0.4185`
- **Do Not Introduce ML Yet:** Simple causal hypotheses evaluated first cleanly; only proceed to ML ranking if simple economic alpha survives both random-entry benchmark and survivorship discount.

## Calendar audit

The 572 ISO weeks include zero-entry weeks and both partial endpoints. All 2,773 funded lots reconcile to the saved weekly series. Exactly 108 weeks (18.9%) had two or three entries and 23 weeks had none. S2 alone averaged 1,714 / 572 = 2.9965 entries per week. The standalone S2 weekly histogram requires its own ledger.

### Attribution within the combined book

| Sleeve | Funded lots | Lots per week | Mean net return per lot (bps) |
|---|---:|---:|---:|
| S1_form4_cluster | 135 | 0.236 | 225.53 |
| S2_abn_vol_cont | 1506 | 2.633 | 51.71 |
| S3_ind_dislocation | 1132 | 1.979 | -5.51 |

S1 and S2 together accounted for 1641 funded lots (2.869/week). They had two or three entries in 191 weeks and zero in 71 weeks. These counts reflect competition with S3 for capital. A new S1+S2 simulation must re-admit candidates with the old caps and timing rules.

This audit updates frequency only. Returns, trial counts and confidence intervals are archived estimates from e332d62. Run `python scripts/event_alpha/run_event_alpha.py` with the historical inputs for the retrospective S1+S2 experiment and separate weekly counts by book.
