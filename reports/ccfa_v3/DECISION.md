# CCFA research decision

All rates include weeks with zero entries. A portfolio entry requires a transition from flat.
Sleeve openings are a separate diagnostic. Overlapping signals need not be independent.

- Portfolios averaging 2–3 entries per week — None
- Portfolios meeting frequency and all performance gates — None
- Below target but passing performance gates — P6_70_30_mod_rv
- Books with 2–3 funded sleeve openings per week — V3_equal_budget_all7

The gates require net Sharpe ≥ 1.40, drawdown magnitude ≤ 12%, positive expectancy, positive Sharpe at 1.5× costs and after removing the best three episodes, and at least 75% positive folds. Controls and hindsight selections are excluded.
Retrospective research only. Keep forward configurations disabled.

| Book | Entries/week | Funded/week | Zero weeks | Weeks with 2–3 entries | Net Sharpe | 1.5× | Max DD | Positive folds | Verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| S5_overnight_gap_delayed | 0.922 | 0.990 | 25.2% | 17.5% | -1.799 | -2.496 | -66.9% | 12.5% | REJECT |
| S6_sector_etf_rv | 0.660 | 0.670 | 44.7% | 10.7% | -0.025 | -0.264 | -15.3% | 50.0% | REJECT |
| V3_invvol_admitted | 0.515 | 0.961 | 55.3% | 6.8% | 0.747 | 0.488 | -6.0% | 75.0% | RESEARCH_DIVERSIFIER |
| V3_nested_admitted | 0.515 | 0.961 | 55.3% | 6.8% | 0.545 | 0.278 | -7.4% | 87.5% | RESEARCH_DIVERSIFIER |
| S7_vol_regime_etf | 0.388 | 0.466 | 68.9% | 6.8% | -0.335 | -0.557 | -12.3% | 25.0% | REJECT |
| P6_70_30_mod_rv | 0.301 | 0.369 | 69.9% | 0.0% | 1.492 | 1.261 | -6.2% | 75.0% | SHADOW_LOW_FREQ |
| P3_70_30_prod_rv | 0.214 | 0.282 | 78.6% | 0.0% | 1.472 | 1.275 | -8.3% | 62.5% | RESEARCH_DIVERSIFIER |
| P4_80_20_basket_rv | 0.214 | 0.282 | 78.6% | 0.0% | 1.572 | 1.372 | -5.7% | 62.5% | RESEARCH_DIVERSIFIER |
| P2_80_20_prod_rv | 0.214 | 0.282 | 78.6% | 0.0% | 1.520 | 1.349 | -9.1% | 62.5% | RESEARCH_DIVERSIFIER |
| P5_70_30_basket_rv | 0.214 | 0.282 | 78.6% | 0.0% | 1.508 | 1.282 | -5.3% | 50.0% | RESEARCH_DIVERSIFIER |
| P8_gross_norm_prod_rv | 0.214 | 0.282 | 78.6% | 0.0% | 1.070 | 0.805 | -12.8% | 50.0% | REJECT |
| P7_invvol_prod_rv | 0.214 | 0.282 | 78.6% | 0.0% | 0.985 | 0.753 | -8.3% | 50.0% | RESEARCH_DIVERSIFIER |
| S3_equity_reversal | 0.184 | 0.233 | 82.5% | 1.0% | -3.162 | -4.120 | -84.5% | 25.0% | REJECT |
| V1_production | 0.146 | 0.146 | 85.4% | 0.0% | 1.541 | 1.414 | -10.8% | 62.5% | RESEARCH_DIVERSIFIER |
| V22_nested_rv | 0.136 | 0.136 | 86.4% | 0.0% | 0.019 | -0.224 | -8.6% | 50.0% | REJECT |
| S4_equity_momentum | 0.010 | 0.010 | 99.0% | 0.0% | -1.415 | -1.585 | -75.3% | 25.0% | REJECT |
| V3_equal_budget_all7 | 0.010 | 2.631 | 99.0% | 0.0% | -2.564 | -3.430 | -42.4% | 12.5% | REJECT |


## Replay scope

The 103 weekly portfolio counts in PORTFOLIO_ENTRIES_BY_WEEK.csv were rebuilt from the e313a72 ledger. Totals, zero-week shares and shares of weeks with two or three entries reconcile for all 21 books. The original 489 evaluation sessions permit at most 244 flat-to-active entries (2.37 per week) because at least one flat session separates entries. Two per week would require 206 entries. The fastest recorded book had 95.

Return statistics, sleeve counts and fold checks above are the archived estimates. The original run split returns into equal chunks. Rerun to apply actual 63-session boundaries, stricter sleeve deduplication and the new sector trial. Historical constituents, delistings and borrow availability remain limitations. No forward results are claimed.

## Offline reproduction

Run `python -m src.ccfa_v3.frequency` for the ledger check. Run `python scripts/run_ccfa_v3_research.py --cached-panel outputs/ccfa_v3/panel.csv` from the repository root to evaluate the full local panel in outputs/ccfa_v3/offline_research. The archived panel SHA256 is in DATA_MANIFEST.md.

S8 is an exploratory standalone sector ETF trial. It uses trailing 1, 5 and 20-session relative ranks and 126 sessions of settled one-session forward returns. It holds two names per side at 25% each only when the estimated spread exceeds 1.5 times estimated round-trip fees plus borrow. Its decisions cannot change the seven-sleeve baseline. No weekly quota is imposed.
