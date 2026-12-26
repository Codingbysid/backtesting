# Root cause

First divergent session: **2025-12-15**.

First divergent stage: **ETF weekly execution**.

The decision session was 2025-12-12, a Friday. Canonical V9 executed the new defensive target at the 2025-12-15 open. The forward path kept the prior week's ETF weights.

| Instrument | Canonical | Forward | Gap |
|---|---:|---:|---:|
| TLT raw ETF weight | 0.17654278567472376 | 0.16683544672934902 | 0.009707338945374733 |
| TLT combined target | 0.11913333455193607 | 0.1125826978109982 | 0.006550636740937879 |

Equity scale, equity weights, and equal-risk allocation matched on that session and on every earlier replay session.

## Defect

`next_etf_targets()` built the ETF schedule from closes truncated at the decision session, then asked for a target on the next execution session. That next session was absent from the truncated close calendar, so the week-end decision never mapped onto the following open. The returned target was the previous week's holding. The miss repeated on later weekly execution sessions, including holiday-shortened weeks.

## Why settlement-only parity passed

The settlement replay injected the canonical ETF targets, allocation, and equity weights. It never called `next_etf_targets()`.

## Why full-pipeline parity failed

The independent replay generated ETF targets through the production next-session path. The missed weekly executions changed holdings, fees, cash, and NAV. Generated events matched. One extra funded lot, TMO on 2026-12-14, came from planning on 62 invented future sessions past the research calendar. That entry is outside the 252-session window, which ends on 2026-12-11.

## Correction

The ETF schedule now appends only the known next execution session. Decision weights still use closes through the decision session. Historical lot planning stays on the observed calendar. Execution-session equity scale is applied only after that open is known. Allocation no longer depends on a copied future return.

## Genuine paper orders

The genuine account is still $100,000 cash, `WAITING_FOR_MARKET`, with no positions, pending orders, or fills. The defect did not change any genuine order. It would have missed the first weekly ETF rebalance once forward decisions began.
