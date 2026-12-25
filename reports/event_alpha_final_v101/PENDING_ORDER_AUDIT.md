# Pending order audit

Activation: 2026-12-25T09:02:18+00:00
Decision session used by the original orders: 2026-12-24
Intended execution: 2026-12-28 open
December 28 opening prices were not fabricated. Orders were not executed.

The original pending orders used the weights already scheduled for the 2026-12-24 open. The corrected next-session builder produces different 2026-12-28 targets. The original records were preserved and marked BLOCKED_AUDIT so they cannot execute.

| Ticker | Sleeve | Original target | Corrected target | Estimated notional | Estimated cost | Decision timestamp | Latest source date | Expected execution | Verdict |
|---|---|---:|---:|---:|---:|---|---|---|---|
| DBC | ETF | 0.14122789156229118 | 0.14177483013347253 | 14122.79 | 7.06 | 2026-12-25T09:18:27+00:00 | 2026-12-24 | 2026-12-28 | BLOCKED_AUDIT |
| UUP | ETF | 0.4488552988291111 | 0.4505935976388791 | 44885.53 | 22.44 | 2026-12-25T09:18:27+00:00 | 2026-12-24 | 2026-12-28 | BLOCKED_AUDIT |

No equity orders were present. Combined original exposure was below 100%. The timing defect is the reason for the block.
