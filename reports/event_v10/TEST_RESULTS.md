# Event Alpha V10 — Automated Test Results

- Command: `python3 -m pytest -q`
- Result: **`237 passed in 13.69s`** (`204` existing repository tests + `33` new Event Alpha V10 tests)
- V10 suite (`tests/event_alpha_v10/test_v10_fundamental.py`): **`33/33 passed`**
- Protected-file & cache-hash checks: **PASS** (CCFA, Production V1, AWS, shadow DBs, and V1–V9 frozen implementations untouched)

## All 33 Event Alpha V10 Tests Passed
1. `test_original_filing_version_preserved`
2. `test_future_restatement_cannot_change_past`
3. `test_future_peer_filing_cannot_change_rank`
4. `test_no_period_end_information_leakage`
5. `test_acceptance_timestamp_causality`
6. `test_early_close_handling`
7. `test_full_session_information_delay`
8. `test_quarterly_cash_flow_reconstruction`
9. `test_annual_minus_q3_reconstruction`
10. `test_balance_sheet_not_differenced`
11. `test_fiscal_year_transition`
12. `test_incompatible_units_rejected`
13. `test_missing_inventory_not_zero`
14. `test_missing_financial_data_not_imputed`
15. `test_industry_neutral_ranking`
16. `test_minimum_peer_count`
17. `test_historical_membership_causality`
18. `test_delisting_handling`
19. `test_issuer_identifier_mapping`
20. `test_no_future_price_leakage`
21. `test_equity_position_constraints`
22. `test_combined_physical_holdings`
23. `test_overlapping_event_attribution`
24. `test_no_double_execution_costs`
25. `test_no_unintended_leverage`
26. `test_actual_funded_event_count`
27. `test_same_risk_free_benchmark`
28. `test_cash_interest_reconciliation`
29. `test_independent_stress_paths`
30. `test_paired_bootstrap_reproducibility`
31. `test_protected_files_untouched`
32. `test_dashboard_generation`
33. `test_report_consistency`
