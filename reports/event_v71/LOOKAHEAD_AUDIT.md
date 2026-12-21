# Look-ahead audit

## Defect

`src/event_alpha_v7/reversal.py` `event_window_mask` blocked five sessions before a later earnings or insider signal. A trade decision could therefore depend on an event that had not yet been observed.

The causal replacement blocks only from the known signal session through five sessions after it. No scheduled-event dataset was available, so later realized events were not treated as known in advance.

## Effect

| Item | Legacy mask | Causal mask |
|---|---:|---:|
| Candidates | 3471 | 3585 |
| Candidates only in this mask | 0 | 114 |
| Funded trades | 2977 | 3031 |
| Funded trades shared | 2921 | 2921 |
| Funded trades only in this mask | 56 | 110 |
| Trade expectancy, bps | -6.61 | +6.73 |
| Portfolio Sharpe | -1.608 | -1.183 |

166 funded trades differ. The causal mask added 114 candidates. Funded trades also changed because the five-session hold spacing depends on which earlier candidates were admitted.

The correction improved the reversal book and still left it deeply negative. Trade expectancy turned slightly positive while the hedged, volatility-scaled portfolio Sharpe remained -1.183. The trade-level figure is not the portfolio result. Residual reversal is not promoted.

## Timestamps retained

The V7 early-close cutoff remains 12:45 ET on 13:00 closes and 15:45 ET otherwise. Missing acceptance timestamps still map to the next session after the filing date. Weekend acceptance maps to the next session. Tests cover those cases.

## Allocation timing

A V7 equity return labeled on date t is the open-to-open move from t to the next session. That return is known at the next open, not before it. V71_4 allocation uses an extra lag. The mean absolute allocation-weight difference versus the legacy one-session lag is 0.0048.
