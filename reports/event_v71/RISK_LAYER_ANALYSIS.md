# Risk layer analysis

V71_4 keeps the equity book's internal 8% volatility scale and then applies a second portfolio scale. V71_6 removes only the intermediate equity scale. Signals, name limits, sector limits, the 100% gross cap, the 8% portfolio target, and zero cash yield stay the same.

| Item | V71_4 | V71_6 |
|---|---:|---:|
| Sharpe | 1.446 | 1.377 |
| CAGR | 7.90% | 8.85% |
| Max drawdown | -6.47% | -9.77% |
| Annual volatility | 5.36% | 6.30% |
| Average cash | 23.18% | 12.34% |
| 1.5x cost Sharpe | 1.323 | 1.274 |
| 2025-2026 Sharpe | 2.294 | 2.037 |

The single risk layer deploys more capital and raises CAGR by about 0.95 percentage points. Sharpe falls by 0.069. Drawdown worsens. The single layer does not improve the portfolio on the frozen risk-adjusted gate, and it still misses Sharpe 1.50 and CAGR 10%.

Multiple volatility controls do reduce capital efficiency. They also reduced realized volatility in this sample. Removing the redundant layer is not adopted.
