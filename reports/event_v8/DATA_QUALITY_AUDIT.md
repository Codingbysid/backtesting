# Data quality audit

Classification: `PARTIAL_POINT_IN_TIME`.

The 121-name equity list is a contemporary research universe. Wikipedia date-added fields exist for most of those names, but three names have no date. A current constituent list with added dates is not a historical membership reconstruction.

Free sources obtained:

- Wikipedia current S&P 500 table.
- Wikipedia historical additions and removals, 251 changes from 2016 through 2026-12-14.
- A third-party daily constituent file that ends on 2019-01-11.
- Yahoo adjusted prices for the predeclared ETF additions.

Not obtained:

- Official membership with publication timestamps.
- Delisting returns.
- Prices for former members absent from the caches.
- Historical sectors for removed names.

V8_3 is `DATA_BLOCKED`. Remaining equity results are survivor-universe diagnostics.
