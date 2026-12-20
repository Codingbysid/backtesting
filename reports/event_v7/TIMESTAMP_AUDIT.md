# Event Alpha V7 — Timestamp Audit

V6 used a fixed 15:45 ET acceptance cutoff. V7 recomputes signal dates in `src/event_alpha_v7/timestamps.py`. The cutoff is the actual XNYS close minus 15 minutes. Early-close dates come from the XNYS calendar and are listed in `src/event_alpha_v7/calendar.py`. V6 source files and caches were not edited.

## Early-close window

On an early close the market ends at 13:00 ET, so the causal cutoff is 12:45 ET. A filing accepted from 12:45 through 15:45 on those sessions was treated by V6 as available for that session.

In the 121-name Form 4 cache, no purchase in that window exists. One Form 4 purchase was accepted on an early-close date, 2024-11-29 at 17:12 ET, which is after both the old and new cutoffs. Its signal date does not change.

In the 121-name earnings cache, four filings fall in the window:

| Ticker | Acceptance ET | Old signal | Same-day reaction | New signal |
|---|---|---|---:|---|
| TSLA | 2017-07-03 15:21 | 2017-07-03 | -2.49% | next session |
| NKE | 2018-07-03 14:31 | 2018-07-03 | -2.64% | next session |
| ABBV | 2024-07-03 14:07 | 2024-07-03 | -1.28% | 2024-07-05 |
| ABBV | 2025-07-03 13:07 | 2025-07-03 | -0.77% | next session |

None of the four passed the old +2% earnings filter on the early-close day. After correction, ABBV on 2024-07-05 had a +2.08% reaction and became a raw S2 candidate. It failed the V6_F sector-volatility filter. The 20-session cooldown from that raw event then removed the funded-universe candidate ABBV on 2024-07-25. That candidate was not a V6_F funded lot.

## Performance impact

Corrected V6_F, reported as V7_0, matched the reproduced benchmark exactly: 1,133 lots, Sharpe 1.077517, CAGR 9.743231%, drawdown -13.063836%. The timestamp correction changed candidate membership and did not change funded performance on this sample.

## Other timestamp checks

One earnings signal, ORCL with acceptance 2026-12-14 21:15 UTC, maps to 2026-12-15 on the wider calendar. That session is outside the 121-name evaluation calendar, so it cannot trade. No Form 4 signal in the 121-name file falls outside that calendar.

The earnings clock is SEC acceptance of the 8-K item 2.02 filing. The cache does not contain a separate earnings-release timestamp. If a company released results before the 8-K acceptance, the signal date can lag the public announcement. That lag is disclosed and was not imputed.

Missing Form 4 acceptance timestamps still use the next trading day after the filing date.
