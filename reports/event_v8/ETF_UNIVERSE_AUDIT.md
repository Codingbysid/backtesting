# ETF universe audit

All predeclared additions had complete adjusted prices from 2015-01-02 through 2026-12-15.

2015 median dollar volume:

| ETF | Median $ volume |
|---|---:|
| SHY | $72.1m |
| TIP | $39.3m |
| SLV | $81.6m |
| EFA | $828.8m |
| EEM | $1,504.0m |
| VNQ | $199.3m |
| DBA | $5.5m |
| DBE | $0.54m |

DBE failed the frozen $5 million screen and was excluded before performance was computed.

The broader inverse-vol book, V8_4, printed Sharpe 1.072 and CAGR 4.76%. The grouped book, V8_5, printed Sharpe 1.116 and CAGR 7.24%. Neither improved on V8_0.

International equity and real estate raise equity-market dependence. V8_5 SPY beta is 0.237, versus 0.121 for V8_0.

TLT and IEF correlation is 0.91. Adding SHY increases nominal-bond redundancy.
