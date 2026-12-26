# Full-pipeline parity

Independent matched-state replay evaluated 252 sessions. Decisions were generated from the production as-of path. Canonical weights were comparison-only.

| Metric | Maximum gap | Required | Pass |
|---|---:|---:|---|
| NAV | 0.0000000003 | 0.01 | Yes |
| Cash | 0.0000000001 | 0.01 | Yes |
| Fees | 0.0 | 0.01 | Yes |
| Interest | 0.0 | 0.01 | Yes |
| Weights | 0.0 | 1e-8 | Yes |
| Holdings | 0 mismatches | equivalent | Yes |
| Funded identities | 0 mismatches | exact | Yes |

Cold-start replay remained in the same test module and passed.

Frozen V9_0 metrics remain:

- Net Sharpe 1.521934531529759
- Excess Sharpe 1.0785284692626644
- Session CAGR 8.337562792767603%
- Maximum drawdown -6.361412463272531%
- Fees $22,100.63
- Interest $7,707.54
