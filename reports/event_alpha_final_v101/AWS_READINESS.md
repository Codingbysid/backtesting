# AWS readiness

No cloud resources were created.

The handler now returns a structured result and propagates failure. Persistence helpers restore a snapshot, verify integrity, and reject a checksum mismatch. The package is still not connected to a live S3 bucket.

A fresh container does not automatically contain gitignored research caches. Required runtime artifacts include:

| Artifact | Approximate size |
|---|---:|
| outputs/event_alpha/ohlcv_2016_2026.parquet | 15.3 MB |
| outputs/event_alpha_v5/ohlcv_sp500_2016_2026.parquet | 56.7 MB |
| outputs/event_v7/etf_ohlcv.parquet | 0.43 MB |
| outputs/event_alpha_v5/sec_form4_purchases.parquet | 0.77 MB |
| outputs/event_alpha_v5/earnings_8k.parquet | 0.88 MB |
| outputs/event_v71/rates/ | local Treasury CSVs |
| data/event_alpha_v9_final.sqlite | account state |

These files must be supplied to the runtime separately. AWS deployment remains blocked until that warm-up bundle and persistence wiring are actually provisioned.
