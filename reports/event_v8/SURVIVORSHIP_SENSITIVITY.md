# Survivorship sensitivity

V8_2 applies the Wikipedia date-added filter to the original equity events, then rebuilds the combined book.

| Book | Entries | Sharpe | CAGR | Max DD |
|---|---:|---:|---:|---:|
| V8_0 | 1133 | 1.446 | 7.90% | -6.47% |
| V8_2 | 1116 | 1.360 | 7.37% | -6.47% |
| V8_1 | 1133 | 1.522 | 8.34% | -6.36% |
| V8_2_CASH | 1116 | 1.436 | 7.80% | -6.36% |

The date-added filter lowers Sharpe by about 0.086. The 20-session interval versus V8_0 excludes zero. This is evidence that the survivor list affects the equity sleeve. It is not a complete survivorship correction, because former members remain absent.

These results are not unbiased point-in-time performance.
