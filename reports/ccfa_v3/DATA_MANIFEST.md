# CCFA V3 Data Manifest & Reproducibility Record

- **Git commit (start)**: `6f5bbc7`
- **Python**: `3.13.9` | **pandas**: `2.3.3` | **numpy**: `2.3.5` | **scipy**: `1.16.3` | **statsmodels**: `0.14.5` | **yfinance**: `1.8.0`
- **Random seed**: `42`
- **Panel range**: `2024-01-02` to `2026-12-14` (`741` exchange sessions; outer eval starts at bar `252` = `2025-01-02`, leaving `489` outer test sessions across `8` blocks of up to `63` sessions)
- **Universe counts**: `13` ETFs + `7` tankers + `118` sector equities = `138` tickers (`102258` rows in `outputs/ccfa_v3/panel.csv`)

## V1 Snapshot Reproduction (Offline, Read-Only)

- Common days vs `paper_daily_signals.csv`: `742` | Regime match: `100.0%` | Weight match: `100.0%`
- `A_production` full V2 snapshot: `19` entries, Net Sharpe `1.373`, Max DD `-10.81%`

## Reproduction Commands

```bash
python3 -m pytest -q tests ccfa_launch
python3 scripts/run_ccfa_v3_research.py
python3 -m ccfa_launch.research outputs/ccfa_v3/panel.csv outputs/ccfa_v3/run_001
```

## Immutable Input Hashes

```
                                             file       bytes                                                           sha256
   outputs/ccfa_v2/snapshot/market_ohlcv_gulf.csv   88412.000 9924cc82b9fb049b4d602570d0d380e37af64b4765b86ee4373af08cdaa55934
outputs/ccfa_v2/snapshot/osint_us_gulf_5y.parquet   72152.000 abcda53df47e5c038a6ad86c9957f8416fa4143efe7c36fb5930e1c894204f1f
 outputs/ccfa_v2/snapshot/paper_daily_signals.csv  116128.000 988cb70e61487962391b62c3dea04095b54ce7487acfdf8844f2abf3bd865d9e
  outputs/ccfa_v2_1/tanker_universe_ohlcv.parquet  176107.000 adae05c1db6a82e705554e5f464dd29ad84d8093a116cc0ea7dd525fee9e2b76
          outputs/ccfa_v3/v3_market_cache.parquet 3049800.000 ece1865c115a02114351d00e0d4c5c4ea08fe70572531b7812e1205cae5355b3
                        outputs/ccfa_v3/panel.csv 7500300.000 74798859f448530f823b84992f38ad9d31d3057d1905059bf3cf1934e625069e
```
