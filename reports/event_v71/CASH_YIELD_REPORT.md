# Cash yield report

## Source

The frozen protocol named FRED DTB3. That download failed. The experiment used the official U.S. Treasury daily 13-week bill coupon-equivalent yield for 2015-2026. The coupon equivalent is an investment yield, quoted in percent and converted to a decimal.

The rate applied on a session is the last published rate strictly before that session. Accrual uses actual calendar days over 360. A 50 bp annual haircut is applied. The credited rate is floored at zero. Only cash remaining after positions is credited. Restricted balances were not modeled separately because the long-only account has no short collateral.

This is a research variant. The zero-yield books are unchanged.

## Result

| Item | V71_4 zero yield | V71_5 cash yield |
|---|---:|---:|
| Conventional Sharpe | 1.446 | 1.523 |
| Excess-return Sharpe | 1.446 | 1.073 |
| CAGR | 7.90% | 8.34% |
| Max drawdown | -6.47% | -6.36% |
| 1.5x cost Sharpe | 1.323 | 1.400 |
| Average cash | 23.18% | 23.18% |
| Ending NAV multiple | 2.295 | 2.400 |

Historical cash yield added about 0.44 percentage points of CAGR. Terminal wealth is about 4.6% higher than the zero-yield book. The conventional Sharpe crosses 1.50 only because idle cash earns interest. The excess-return Sharpe is 1.073. CAGR remains below 10%.

The 50 bp haircut is already in the credited yield. A zero-haircut sensitivity was not added after the results.

V71_5 does not meet the frozen gates.
