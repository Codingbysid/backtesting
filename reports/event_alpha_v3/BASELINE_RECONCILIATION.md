# Baseline reconciliation

The sector entry list is the published S1+S2 book. Risk variants do not add or delete signals; they only resize or hedge the same lots.

- Fresh engine trades: 1443. Archived ledger: 1443.
- Entry identity match versus `reports/event_next/sector_ledger.csv`: 100.0%.
- Engine net Sharpe: 0.7361. Replay max absolute daily gap versus the engine: 0.000000.
- Input hashes are in `manifest.json`.

All figures are retrospective on the 2016–2026 cache.
