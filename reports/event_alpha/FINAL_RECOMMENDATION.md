# Event Alpha Engine — Final Recommendation

## Verdict: **`ITERATE_OR_EXPAND_UNIVERSE`** (`3/6` Quantitative Targets Cleared)

| Target | Threshold | Observed (`Combined_3_Sleeves`) | Pass |
| --- | --- | ---: | --- |
| Trade Frequency | >= 2.00 / wk | 5.036 / wk (2773 trades) | True |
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
