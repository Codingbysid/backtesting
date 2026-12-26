# Event Alpha V9.0 Final — Release Bundle Audit (`v1.0.4`)

Built cleanly from corrected `production/event-alpha-v9-launch` source (never reuses stale `release_bundle/`).

| Attribute | Value |
|---|---|
| Bundle Directory | `outputs/event_alpha_final/release_bundle_v104/` |
| Archive | `outputs/event_alpha_final/release_bundle_v104.tar.xz` |
| Manifest | `outputs/event_alpha_final/release_bundle_v104.manifest.json` |
| Engine Version | `1.0.4` |
| Config Hash | `78f3814e9a99f2db5ee817a260e7e58d6f614666c3da3ee7a2d738c13590fcfb` |
| File Count | `148` |
| Unpacked Size | `17.76 MB` |
| Compressed Archive Size | **`10.62 MB`** (vs. `44 MB` prior bundle) |
| Bundle SHA-256 | `bdf0dcde71a6285e92359a71cfe132c96e562b452a7c2078b4720da913be398e` |
| Isolated Temp-Dir Startup | **`PASS`** (`ok=true`, `engine=1.0.4`, all 6 allowed phases loaded) |
| `deploy.sh --plan` Checksum | **`VERIFIED`** |

## Included Contents
- Exact 105-file runtime Python import closure (corrected `src/event_alpha_final/`, `deploy/event_alpha_final/{handler.py,persist.py,requirements.txt}`, required transitive deps only).
- `config/event_alpha_final/v9_0.json`.
- 18 minimal warm-up cache files (`ohlcv_2016_2026.parquet`, `sec_form4_purchases_2016_2026.parquet`, `earnings_8k.parquet`, `sec_form4_purchases.parquet`, `universe_sp500.csv`, `etf_ohlcv.parquet`, `tbill_2015..2026.csv`).

## Excluded Contents (Verified)
- `data/event_alpha_v9_final.sqlite` and `data/paper_trading.db` (genuine account snapshots kept separate from image).
- `src/event_alpha_v11/`, `src/event_alpha_v12*`, raw SEC HTML archives, tests, reports, `__pycache__/`, `.git/`, `.env`, secrets.

*Note: Bundle is rebuilt cleanly after final code edits; final SHA-256 matches `release_bundle_v104.sha256` locally.*
