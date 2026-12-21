# Event Alpha V10 — Accounting Normalization Report

- Issuers normalized: `121`
- Point-in-time filing vintages created (`2015-06` onward): `5575`
- Annual Q1–Q4 sum reconciliation checks (`revenue`, `net_income`, `operating_cash_flow`): `35558/36863` (`96.5%` within `1.0%` tolerance)
- Issuers with operating cash flow coverage: `121/121`
- Issuers with operating income coverage: `87/121`
- Issuers with receivables coverage: `97/121`
- Issuers with inventory coverage (never zero-filled): `79/121`

## Fixed 20-Issuer Manual-Inspection Audit Sample

```
ticker                sector  vintages  annual_checks  matched_1pct  match_pct latest_period_end latest_rev_method latest_cfo_method
   CAT           Industrials        46            285           274       96.1        2026-09-30          discrete   ytd3_minus_ytd2
   JPM            Financials        46            216           216      100.0        2026-09-30           missing   ytd3_minus_ytd2
    PG       ConsumerStaples        47            321           315       98.1        2026-09-30          discrete          discrete
   CVX                Energy        47            315           307       97.5        2026-09-30          discrete   ytd3_minus_ytd2
   WMT       ConsumerStaples        47            315           297       94.3        2026-10-31          discrete   ytd3_minus_ytd2
   JNJ            Healthcare        46            303           302       99.7        2026-09-27          discrete   ytd3_minus_ytd2
   NKE ConsumerDiscretionary        46            312           312      100.0        2026-08-31          discrete          discrete
  AAPL            Technology        46            312           312      100.0        2026-09-26     fy_minus_ytd3     fy_minus_ytd3
    HD ConsumerDiscretionary        46            309           309      100.0        2026-11-01          discrete   ytd3_minus_ytd2
   UNH            Healthcare        46            309           309      100.0        2026-09-30          discrete   ytd3_minus_ytd2
    VZ CommunicationServices        46            297           297      100.0        2026-09-30          discrete   ytd3_minus_ytd2
   NEE             Utilities        46            309           291       94.2        2026-03-31          discrete          discrete
   HON           Industrials        47            315           314       99.7        2026-09-30          discrete   ytd3_minus_ytd2
  MSFT            Technology        46            312           298       95.5        2026-09-30          discrete          discrete
  COST       ConsumerStaples        48            273           273      100.0        2026-08-30     fy_minus_ytd3     fy_minus_ytd3
  AMZN ConsumerDiscretionary        46            916           902       98.5        2026-09-30          discrete          discrete
   PLD            RealEstate        46            277           199       71.8        2026-03-31          discrete          discrete
  NVDA            Technology        46            309           309      100.0        2026-10-25          discrete   ytd3_minus_ytd2
   LIN             Materials        35            206           206      100.0        2026-09-30          discrete   ytd3_minus_ytd2
   XOM                Energy        46            278           271       97.5        2026-09-30          discrete   ytd3_minus_ytd2
```

## Normalization Rules Enforced

- Original filing versions are preserved in immutable raw caches; later amendments (`10-K/A`, `10-Q/A`) create new vintages observable ONLY at the amendment's `known_at` timestamp.
- Balance-sheet facts (`total_assets`, `accounts_receivable`, `inventory`, etc.) are point-in-time snapshots and are NEVER differenced.
- Flow facts prefer discrete quarterly observations (`70–115` days) and otherwise apply exact cumulative YTD subtraction sharing the same `period_start` (`±7` days) and fiscal year.
- 52-week and 53-week fiscal calendars are supported conservatively via duration ranges (`70–115`, `160–205`, `250–295`, `340–395` days).
- Non-USD units and non-finite numbers are rejected; missing inventory and missing quarters remain `NaN`.
