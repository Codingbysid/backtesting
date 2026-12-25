# Incremental parity versus canonical V9_0

Status: **PASS**

The canonical terminal liquidation is excluded from ongoing-book comparisons.
Parity uses a disposable replay and does not write to the forward paper account.

| Check | Max abs diff | Tolerance | Pass |
|---|---:|---:|---|
| nav | 0.0 | 0.01 | True |
| cash | 0.0 | 0.01 | True |
| fees | 0.0 | 0.01 | True |
| interest | 0.0 | 0.01 | True |
| net_ret | 0.0 | 1e-08 | True |
| holdings | 0.0 | 0.01 | True |
| window_sessions | 252.0 | 252.0 | True |
