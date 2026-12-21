# ETF warm-up audit

The legacy loader reindexed ETF prices onto the 2016 evaluation calendar before computing indicators. The first evaluation sessions therefore had no 126-session momentum, even though the cache starts on 2015-01-02.

The corrected loader computes momentum and volatility on the full ETF history, then measures performance only on the evaluation calendar. The last pre-evaluation weekly signal may execute on 2016-01-04. The book starts in cash. No 2015 P&L is imported. The first evaluation entry pays cost.

| Book | Sharpe | CAGR | Max DD | ETF entries |
|---|---:|---:|---:|---:|
| Legacy V7_C | 0.793 | 5.64% | -11.45% | 101 |
| V71_2 warm-up only | 0.905 | 6.65% | -11.45% | 104 |
| V71_3 warm-up and share accounting | 0.902 | 6.63% | -11.46% | 104 |

Discarding warm-up history lowered standalone ETF Sharpe by about 0.111 and CAGR by about 1.01 percentage points versus V71_2. Drawdown was essentially unchanged.

V71_2 keeps constant weights and does not charge terminal liquidation. V71_3 adds share drift and liquidation. That second change is small.
