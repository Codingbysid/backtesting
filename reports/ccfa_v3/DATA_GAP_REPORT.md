# CCFA V3 Data Gap & Survivorship Bias Report

## 1. Point-in-Time Historical Index Membership & Delisted Equities

- **Missing historical index constituents**: Free/public `yfinance` feeds do not supply historical S&P 500 or Russell 1000 constituent membership tables or delisted equity histories.
- **Survivorship bias disclosure**: All 118 US sector equities and 7 tankers in `outputs/ccfa_v3/panel.csv` are surviving public tickers active through `2026-12-14` (`auto_adjust=True`). Results for `S3_equity_reversal`, `S4_equity_momentum`, `S5_overnight_gap_delayed`, and the 7-tanker universe are therefore **exploratory** with positive survivorship bias relative to a full point-in-time delisting-inclusive institutional database.
- **Causal liquidity gating**: Eligibility (`0/1`) on each session `t` uses strictly lagged 20-day median dollar volume (`shift(1).rolling(20)`) with a `$20M` floor for general US equities (`$3M` for small-cap tankers with `40 bps` cost below `$5M`).

## 2. Missing / Excluded Tickers & Trailing Date Alignment

- **Excluded candidate tickers**: `{'AVB': 'incomplete_bars(740)', 'EQR': 'incomplete_bars(740)', 'EA': 'incomplete_bars(740)'}` (`AVB`, `EQR`, `EA` returned missing/empty bars in `yfinance` across the evaluation window and were excluded rather than fabricated).
- **Trailing date `2026-12-15`**: `yfinance` returned `NaN` opens on `2026-12-15` for the downloaded equity/tanker tickers, so the common V3 exchange-session panel ends cleanly on `2026-12-14` (`741` sessions).
- **Borrow & short locate**: Because `yfinance` provides no historical short-locate or hard-to-borrow rates, we model uniform conservative borrow (`200 bps/yr` stocks, `50 bps/yr` ETFs) and test `1.5x / 2x / 3x` cost stress.
