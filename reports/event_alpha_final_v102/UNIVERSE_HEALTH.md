# Universe health

The frozen reference universe remains 121 names. Unavailable names are reported and are not replaced.

| Ticker | Last valid session | Data source | Failure reason | Current eligibility | Required action |
|---|---|---|---|---|---|
| AVB | 2026-08-14 | Yahoo research cache / yfinance | `YFPricesMissingError`: possibly delisted; live sessions 2026-12-16 through 2026-12-24 are missing. No CIK in the frozen universe file. | Ineligible under lagged price/liquidity rules because current prices are missing | Retry public Yahoo quotes; do not substitute another REIT |
| EA | 2026-08-04 | Yahoo research cache / yfinance | `YFPricesMissingError`: possibly delisted; live sessions missing. No CIK in the frozen universe file. | Ineligible while prices are missing | Retry public Yahoo quotes; do not substitute another communications name |
| EQR | 2026-08-17 | Yahoo research cache / yfinance | `YFPricesMissingError`: possibly delisted; live sessions missing. No CIK in the frozen universe file. | Ineligible while prices are missing | Retry public Yahoo quotes; do not substitute another REIT |

No Form 4 or 8-K rows for these tickers are present in the V5 caches. The paper account holds none of them, so the missing quotes do not block the whole account. A held position with a missing open would still fail closed.
