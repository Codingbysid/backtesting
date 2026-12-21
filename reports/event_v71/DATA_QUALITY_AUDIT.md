# Data quality audit

Cache hashes matched the frozen protocol. No cache was regenerated.

The 121-name evaluation calendar remains 2016-01-04 through 2026-12-14, 2,753 sessions and 572 ISO weeks. The ETF cache covers 2015-01-02 through 2026-12-15 with no missing defensive ETF opens or closes.

`AVB`, `EA`, and `EQR` remain fully missing in the equity panel. `DOW` remains partial. The physical account requires a valid open only when a name is held or traded. Unheld missing prices are ignored. A missing held price raises.

The universe is still a contemporary liquid-name list. Former index members are absent. Results remain survivorship-biased.

Prices are Yahoo adjusted series. Corporate actions are embedded in the adjusted path. Raw executable prices, borrow locates, and odd-lot constraints were not modeled.

FRED DTB3 could not be downloaded. Cash-yield research used the official Treasury daily 13-week coupon-equivalent yield instead. That substitution is documented in CASH_YIELD_REPORT.md.

2015 ETF history was used only for indicator warm-up. Evaluation P&L starts on 2016-01-04 with fresh capital.
