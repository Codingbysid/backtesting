# CCFA V2.1 Accounting & Reproducibility Audit

## 1. Summary of Phase 0 Fixes

- **Bug 1 (Exit-cost exclusion in `_episode_nets`)**: Fixed `_episode_nets` and added `build_trade_ledger()` in `src/ccfa_v2/execution.py` and `src/ccfa_v2/diagnostics.py`. On normal exits, the first flat session's exit cost is compounded into the episode. On terminal liquidation, the engine's final-session liquidation cost is included exactly once without double charging.
  - Synthetic flat-price fade verification: gross = `0.00 bps`, transaction cost = `30.00 bps`, ledger net = `-29.98 bps`, reported expectancy = `-29.98 bps` (previously `-15.00 bps`).
- **Bug 2 (Calendar-day overlap bug)**: Replaced `(stamp - last).days >= horizon` with `nonoverlapping_events(dates, sessions, horizon)` using exact positions in the exchange trading-session calendar (`Friday -> Monday = 1 trading session`).
- **Bug 3 (Missing future returns turning into 0.0)**: Replaced `.sum(axis=1)` with `horizon_book_returns()`, enforcing an explicit finite-return mask across every active ticker (`min_count=len(active_cols)`). Unsettled horizons return `NaN`.
- **Bug 4 (Incomplete walk-forward & Sleeve H leakage)**: Updated `H_admitted_on_first_60pct` in `scripts/run_ccfa_v2_research.py` so sleeves are admitted strictly on the first 60% training slice and evaluated strictly on the subsequent 40% out-of-sample slice (`admit_sleeves_on_training`). Added `expanding_window_walk_forward()` with label purging (`purge_bars`) and embargo.
- **Bug 5 (Repository reproducibility)**: Tracked `src/data/osint_data.py` on branch `research/ccfa-v2-1` (no secrets/credentials; public Open-Meteo, GDELT, Wikimedia, yfinance, and NOAA NDBC endpoints only).

## 2. Production Snapshot Replay Integrity

- Common signal sessions compared with stored paper log: `742`
- Regime match: `100.0%`
- Weight match: `100.0%`
- Isolated replay NAV: `$138,404.51` on `2026-12-14` (`740` settled rows)

## 3. Portfolio Event Separation (Production Control A)

| Event Metric | Count |
| --- | ---: |
| `signal_triggers` | 33 |
| `accepted_signals` | 20 |
| `entries_from_flat` | 19 |
| `direction_changes` | 0 |
| `sleeve_entries` | 0 |
| `rebalances` | 1 |
| `completed_episodes` | 19 |
| `ticker_executions` | 78 |

## 4. Immutable Input Hashes & Reconstruction Procedure

```
                                             file      bytes                                                           sha256
   outputs/ccfa_v2/snapshot/market_ohlcv_gulf.csv  88412.000 9924cc82b9fb049b4d602570d0d380e37af64b4765b86ee4373af08cdaa55934
outputs/ccfa_v2/snapshot/osint_us_gulf_5y.parquet  72152.000 abcda53df47e5c038a6ad86c9957f8416fa4143efe7c36fb5930e1c894204f1f
 outputs/ccfa_v2/snapshot/paper_daily_signals.csv 116128.000 988cb70e61487962391b62c3dea04095b54ce7487acfdf8844f2abf3bd865d9e
     outputs/ccfa_v2/snapshot/paper_daily_nav.csv  71072.000 34d5495a646435648f3217dd2a2a772a1b37e7a65c313819ee3f625fe656905e
  outputs/ccfa_v2_1/tanker_universe_ohlcv.parquet 176107.000 adae05c1db6a82e705554e5f464dd29ad84d8093a116cc0ea7dd525fee9e2b76
```

### Data Reconstruction Procedure (Without Committing Private Caches)
1. Market prices (`FRO`, `STNG`, `USO`, plus V2.1 peers `DHT`, `TNK`, `INSW`, `ASC`, `TRMD`): fetched via `yfinance` with `auto_adjust=True, actions=True`.
2. Exogenous OSINT panel: built via `src/data/osint_data.py` (`load_osint_panel` + `refresh_osint_panel_tail`) combining Open-Meteo ERA5/Forecast weather, Wikimedia/GDELT attention, `^OVX`, and NOAA NDBC station `42035` marine telemetry (max staleness 3 calendar days).
3. V2.1 research outputs are isolated in `reports/ccfa_v2_1/` and `outputs/ccfa_v2_1/`. Production V1 (`scripts/paper_trade_us_gulf.py`, `data/paper_trading.db`) is untouched.
