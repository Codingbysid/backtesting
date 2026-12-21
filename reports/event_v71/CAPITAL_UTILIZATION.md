# Capital utilization

V71_4 realized annual volatility is 5.36%. The nominal target is 8%.

| Measure | V71_4 |
|---|---:|
| Average cash | 23.18% |
| Median cash | 21.63% |
| 90th percentile cash | 40.30% |
| 95th percentile cash | 45.38% |
| Average gross exposure | 76.82% |
| Maximum gross exposure | 100.00% |
| Days below 50% deployment | 2.69% |
| Days below 75% deployment | 38.21% |
| Days below 90% deployment | 86.31% |
| Days with forecast volatility below 8% | 88.88% |
| Days with portfolio scale below 1 | 10.24% |
| Average equity exposure | 19.39% |
| Average ETF exposure | 57.43% |
| Average equity allocation weight | 41.32% |
| Average ETF allocation weight | 57.45% |
| Average forecast volatility | 5.22% |
| Average portfolio scale | 0.988 |

The portfolio-level 8% scale is usually 1. Forecast volatility of the combined proxy averages 5.22%, so the no-leverage cap, not the volatility target, is the binding portfolio constraint on most days.

The larger cash balance sits inside the equity sleeve. Average equity allocation is 41%, but average equity exposure is 19%. The equity book is already volatility-scaled to 8% before the combination. The ETF sleeve is close to fully invested relative to its allocation.

Nested controls therefore leave cash idle. Removing the intermediate equity scale is tested in V71_6. That change raised deployment and CAGR and lowered Sharpe. The controls were not removed from the primary corrected book.

Position, sector, and concurrency limits remain in the equity replay. Their rejected candidates are the same V7_0 capacity rejects. This audit does not re-optimize those limits.
