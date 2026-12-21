# Baseline reconciliation

## V7_0

The V7_0 equity benchmark reproduced exactly.

| Item | Required | Observed |
|---|---:|---:|
| Funded entries | 1133 | 1133 |
| ISO weeks | 572 | 572 |
| Entries/week | 1.9807692307692308 | 1.9807692307692308 |
| Sharpe | 1.0775172699535986 | 1.0775172699535986 |
| CAGR | 0.0974323124861844 | 0.09743231248618445 |
| Max drawdown | -0.1306383639046271 | -0.13063836390462713 |
| 1.5x cost Sharpe | 0.958546328258988 | 0.958546328258988 |

Tolerance for these controls was 1e-9. The match is inside that tolerance.

## V7_D

The original runner combination, before mix costs, reproduced at Sharpe 1.359845.

The published cost overlay was not repository code. It was reconstructed as:

- inverse-volatility weights from the prior 63 sessions, missing weights filled at 0.5
- an 8% portfolio scale capped at 1
- 15 bps on the absolute change in the equity allocation weight
- 5 bps on the absolute change in the defensive allocation weight
- starting weights of zero, so the first session pays 10 bps

That reconstruction matches `outputs/event_v7/run_001/V7_D_costed_daily.csv` to a maximum absolute difference of 2.0e-16.

| Item | Published | Reconstructed |
|---|---:|---:|
| Sharpe | 1.313909 | 1.313909 |
| CAGR | 0.071038 | 0.071038 |
| Max drawdown | -0.065883 | -0.065883 |
| 1.5x cost Sharpe | 1.181421 | 1.181421 |

Status: REPRODUCED.

The overlay charges mix costs on already-net sleeve returns. It is a legacy reconciliation series, not the full physical account.
