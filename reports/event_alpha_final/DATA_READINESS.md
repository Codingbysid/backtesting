# Data readiness

Research caches remain read-only. Forward files live under `outputs/event_alpha_final/live_data/`.

Required sources:

1. Existing equity price provider, continued with yfinance adjusted OHLCV.
2. Existing ETF price provider.
3. SEC EDGAR Form 4.
4. SEC EDGAR 8-K item 2.02.
5. Treasury 13-week coupon-equivalent rates.
6. XNYS calendar.

Missing or stale inputs produce DATA_BLOCKED or PARTIAL_DATA. Missing prices are not treated as zero returns. Frozen research caches are not overwritten.

Yahoo prices remain RESEARCH_ONLY. Full historical membership remains DATA_BLOCKED.

The first forward update retrieved sessions 2026-12-16 through 2026-12-24. AVB, EQR, and EA had no live Yahoo prices and no CIK in the frozen universe file. Those names are recorded as unavailable and are not replaced. Treasury coupon-equivalent rates are current through 2026-12-24.
