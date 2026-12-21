# Cash proxy audit

The legacy proxy is `1 - equity allocation - defensive allocation`.
Physical cash is the account cash balance divided by NAV after the session rebalance.
The terminal liquidation session is excluded because the account is fully in cash after positions are closed.

- Mean legacy proxy: 1.2335%
- Mean physical cash: 23.1561%
- Mean deployable cash: 23.1561%
- Mean gap, physical minus proxy: 21.9226%
- Median gap: 21.4793%
- Maximum gap: 50.0116%
- 5th percentile gap: 4.0984%
- 95th percentile gap: 40.1227%
- Days the proxy understated physical cash: 2752 of 2752

Mean equity allocation and mean defensive allocation already sum close to one. The missing cash is capital left unused inside the sleeves, mainly the equity sleeve when it holds fewer positions than its allocation permits.

The synthetic case remains the unit-test reference: equity allocation 40%, ETF allocation 60%, equity sleeve half invested, ETF sleeve fully invested. The proxy is 0% and physical cash is 20%.
