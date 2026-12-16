# Event Alpha Engine Architecture

## Module Layout
- `src/event_alpha/config.py`: Frozen universe (121 GICS sector equities + 11 sector ETFs + `SPY`), hard exposure caps, cost multipliers, and walk-forward boundaries.
- `src/event_alpha/data_loader.py`: 2016–2026 `yfinance` adjusted OHLCV cache and strictly lagged (`t-1`) 20-day liquidity eligibility (`ADV >= $5M`, `price >= $5`).
- `src/event_alpha/sec_form4.py`: Real SEC EDGAR Form 3/4/5 bulk ZIP extractor (`TRANS_CODE=='P'`, `TRANS_ACQUIRED_DISP_CD=='A'`), amendment `4/A` resolution, duplicate suppression, issuer CIK/ticker mapping, and causal ET `< 15:45` acceptance timestamp gating.
- `src/event_alpha/signals.py`: Three non-ML causal event generators (`S1_form4_cluster`, `S2_abn_vol_cont`, `S3_ind_dislocation`).
- `src/event_alpha/portfolio.py`: Independent overlapping-position accounting engine tracking distinct funded lots at Next-Open execution (`open[t+1]` entry -> `open[t+1+hold]` exit).
- `src/event_alpha/validation.py`: Expanding-window purged walk-forward validation, frozen holdout (`2025-01-01+`), block bootstrap CIs, DSR, matched random-entry control, and ex-best-3/5 trade sensitivity.

## Hard Research Constraints
- Long-only (`long_only=True`), zero leverage, no forced trade quotas
- Max gross exposure: `100%` | Max position: `10%` | Max sector: `30%` | Max concurrent: `15`
- Baseline cost: `15.0 bps` per side (`30.0 bps` round-trip), Next-Open execution
