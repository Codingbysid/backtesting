# Frequency audit

Funded equity entries were counted from the event ledger. A counted event has a unique identifier, an on-calendar execution date, positive applied notional, and a new equity exposure.

| Item | Value |
|---|---:|
| ISO weeks | 572 |
| V72_0 funded entries | 1133 |
| V72_1 funded entries | 1133 |
| V72_2 funded entries | 1133 |
| V72_3 funded entries | 1133 |
| V72_4 funded entries | 1133 |
| Entries per week | 1.9807692307692308 |
| Zero-entry week share | 22.55% |
| Longest drought | 3 weeks |
| Same-ticker overlapping lots | 1 |
| Same-day rolls | 19 |
| V72_1 physical orders | 36399 |
| ETF episodes | 104 |

The historical count of 1,133 was reproduced by the ledger. It was not hardcoded as the combined-book frequency input.

ETF reallocations and physical resizing orders are not equity entries. The preferred band 1.50 to 2.00 is met. Frequency is not the failing gate.
