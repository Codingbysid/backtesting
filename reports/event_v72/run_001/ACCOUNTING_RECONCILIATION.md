# Accounting reconciliation

V7.1 controls reproduced.

- V71_0 Sharpe 1.0775172699535986, exact.
- V71_4 Sharpe 1.4464395164450063, exact within 1e-8.

V72_1 zero-yield combined returns match V71_4. The cash day-count change affects only cash-inclusive books.

V72_1 ending NAV change is $129,477.15 on a $100,000 start. Physical fees are $21,705, matching V7.1.

V72_2 credited $7,708 of cash interest under ACT/365-366. V71_5 had used ACT/360. The Sharpe change is -0.001.

V72_4 independently simulates the equity-only physical account, including cash on uninvested capital. Average cash is 52.76%. Session CAGR is 10.78%.

No material causality failure was introduced. Allocation still uses the extra lag from V7.1.

Accounting is reconciled well enough to freeze V7.2 and start V8. The attributed equity ledger does not yet provide an independent ETF mark-to-market; that residual is disclosed.
