# Event Alpha research pack

Use Cursor Agent in Codingbysid/backtesting on research/event-alpha-calendar, tested at 1dd23ed. Extract the ZIP at repo root. The directory event_next must sit next to src. Run these prompts in order or paste all three together. Stop dependent analysis if inputs are missing. Preserve all production and prior research files. No push, deployment, orders, AWS changes or data purchases.

## Prompt 1 — Establish the baseline

Inspect the current branch and git status. Preserve uncommitted work. Confirm that commit 1dd23ed is an ancestor or the equivalent calendar fixes are present. Work on a new local research branch. Read event_next/run.py, src/event_alpha/portfolio.py, signals.py, validation.py and frequency.py. Use an isolated environment with requirements.txt. Run these commands from repo root.

    python3 -m pytest -q tests/event_alpha event_next
    python3 -m event_next.run

Reconcile every entry against the original ledger. Verify 572 ISO weeks including zero and partial weeks, 2,773 combined entries, and 1,641 S1 plus S2 entries within that book. If the source changed, identify the new dates and counts. Document any discrepancies before proceeding. Distinguish the original funded subset from a standalone S1+S2 replay. Check that the local files outputs/event_alpha/ohlcv_2016_2026.parquet and outputs/event_alpha/sec_form4_purchases_2016_2026.parquet exist. Check last valid filing date, missing SEC quarters, duplicates, amendments and publication timestamps. The archived SEC signals stop on 2026-03-20 even though prices continue into December. Record this coverage limitation. Do not impute missing filings.

## Prompt 2 — Run the five fixed books

Use event_next/run.py without changing parameters. Run the following command using a new directory if run_001 exists.

    python3 -m event_next.run --out outputs/event_next/run_001

The five books are S1 alone, S2 alone, both together from the full candidate lists, and two separate variants of that combined baseline. Sector requires the S2 signal-day return to exceed the sector ETF return by at least two percentage points. Trend requires SPY to close above its prior 200-session mean. Neither filter applies to S1. These filters apply after the original cooldown. No S3, no re-entry quota, no filter stacking, no parameter sweep and no machine learning. Treat all results including 2025–26 as retrospective.

Compare standalone results against the archived control counts of 168 and 1,714 and Sharpes 0.4082 and 0.5190 on the same snapshot. Investigate differences. Check that all named sectors map correctly. Reconcile each book’s weekly totals, ledger entries, drawdown, costs and concurrent exposures. Verify that no unpriced positions were counted in the stress, delayed or fold runs. Rerun with matched data coverage through the last reliable SEC date as an explicitly labeled sensitivity if possible, preserving the first run. Label the two new trials and any sensitivity tests in the research registry. If a cache is unavailable, report the missing file and complete the ledger audit. Synthetic inputs are for tests only.

## Prompt 3 — Make the decision

Read comparison.csv, manifest.json, daily.csv and each book's ledger, weekly and folds CSVs from the completed run. Create reports/event_next/DECISION.md and a comparison CSV. Report trades, calendar weeks, entries/week, percentage of zero weeks, percentage with exactly two or three, longest drought, 13-week rolling frequency, annual concentration, net Sharpe, 2025–26 Sharpe, maximum drawdown, mean net bps per lot, 1.5x and 2x cost Sharpe, one-day delay, positive folds and the paired 95% interval for change in Sharpe vs base. Add per-sleeve and year attribution, including separate results through the last reliable SEC date. Split performance by market regime as a diagnostic only.

Use the original six checks. Average 2–3 funded lots per ISO week inclusive using unrounded counts, net Sharpe at least 1.40, drawdown magnitude at most 12%, positive mean net expectancy, positive Sharpe at 1.5x costs, and at least 75% positive validation folds. Distinguish the mean from the fraction of weeks in band. Count ticker-date duplicates and same-day rolls separately. These metrics count funded event lots, not independent market shocks. Treat values near a rounded threshold as requiring full-precision verification. The paired block intervals are exploratory and do not adjust for searching multiple trials. If the interval overlaps zero, mark the incremental improvement inconclusive. If no strategy clears all gates, say so without changing them. Document universe survivorship, missing Form 4 coverage, market exposure and selection bias. Do not imply future profitability.

Run the targeted tests again and attempt the full suite. Separate unavailable private fixtures from actual test failures. Return the exact output paths, missing data, tests and a concise recommendation. Leave CCFA, V1, all shadow databases and AWS untouched.
