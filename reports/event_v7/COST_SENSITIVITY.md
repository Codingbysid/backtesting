# Event Alpha V7 — Cost Sensitivity

Equity events pay 15 bps per side. Defensive ETFs and sector-ETF hedges pay 5 bps per side. V7_D and V7_F decision figures also charge those rates on changes in the combination mix.

| Book | Base Sharpe | 1.5x Sharpe | 2x Sharpe | One-session delay Sharpe |
|---|---:|---:|---:|---:|
| V7_0 | 1.078 | 0.959 | 0.840 | 1.068 |
| V7_B | 1.036 | 0.917 | 0.797 | 1.022 |
| V7_C | 0.793 | 0.757 | 0.721 | 0.814 |
| V7_D costed | 1.314 | 1.181 | 1.049 | 1.318 |
| V7_E | -1.608 | -2.471 | -3.320 | -1.476 |
| S3 | 0.042 | -0.316 | -0.673 | -0.104 |

V7_0, V7_B, V7_C, and costed V7_D keep a positive Sharpe at 1.5x and 2x costs and after a one-session delay. V7_E is negative in every cost and delay case. S3 turns negative at 1.5x costs.

V7_A stress Sharpe before mix costs is 0.911. Mix costs were not applied to V7_A. Its base CAGR of 5.09% already misses the 10% gate.
