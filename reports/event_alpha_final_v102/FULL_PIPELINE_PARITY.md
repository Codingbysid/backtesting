# Full-pipeline parity

SETTLEMENT_PARITY remains the earlier settlement-only replay. It is not full-pipeline evidence.

Independent full-pipeline matched-state replay ran 252 sessions and generated decisions through the production target builder, versioned persistence, and settlement path. Canonical results were used only for comparison.

| Metric | Maximum discrepancy | Tolerance | Pass |
|---|---:|---:|---|
| Cash | 214.2542946927 | 0.01 | No |
| NAV | 2484.6346447234 | 0.01 | No |
| Fees | not separately within tolerance | 0.01 | No |
| Interest | not separately within tolerance | 0.01 | No |
| Holdings | not separately within tolerance | equivalent | No |

Status: **FULL_PIPELINE_PARITY_FAILED**

The first replayed sessions were within about $1 of canonical cash, and the end-of-window cash gap was about $107. Tolerances were not loosened.

Cold-start replay completed without funding pre-activation equity exposure.

Historical availability note: closing prices were exposed only after the simulated post-close clock. Opening settlement used the next session open. Event generation used causal signal dates filtered to the as-of session.
