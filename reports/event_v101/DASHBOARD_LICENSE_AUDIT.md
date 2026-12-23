# Event Alpha V10.1 — Dashboard Redistribution & License Audit

- File inspected: `reports/event_v10/dashboard.html` (`8.46 MB`, committed at `d572140`)
- Metadata sidecar: `reports/event_v10/dashboard.json` (`{"books": ["V10_0", "V10_1", "V10_2", "V10_3", "V10_4", "V10_5", "V10_6", "V10_7", "V10_8", "V10_9", "V10_10", "V10_11", "V10_12", "V10_13"], "rows": 2753}`)

## Embedded Content Scan (Deterministic Local Python)

| Content Category | Detected? | Notes |
|---|---|---|
| Raw equity/ETF OHLCV prices | `NO` | No raw Open/High/Low/Close/Volume arrays embedded |
| Individual security price histories | `NO` | No per-ticker OHLCV series embedded |
| Raw SEC XBRL financial fact dumps | `NO` | No raw XBRL fact arrays embedded |
| Derived portfolio NAV curves (from Yahoo `RESEARCH_ONLY` OHLCV) | `YES` | Plots aggregate strategy NAV (`V10_0`–`V10_13`) |
| Aggregate strategy metrics & scorecard table | `YES` | Summary Sharpe/CAGR/DD/gate metrics |
| Bundled Plotly.js library | `YES` | Explains bulk of file size (`8.46 MB`) |

## Assessment

- **Raw restricted records / prices:** None detected. No raw Yahoo Finance price tables, WRDS data, or raw filing dumps are present.
- **Derived artifacts:** Aggregate NAV curves and returns derived from `RESEARCH_ONLY` Yahoo Finance OHLCV remain committed at `d572140`. Under Yahoo Finance ToS, derived outputs are **not cleared for commercial redistribution**.
- **Action taken:** Existing published files were NOT deleted and Git history was NOT rewritten. Future dashboards (V10.1/V11) remain local-only under `outputs/`.
