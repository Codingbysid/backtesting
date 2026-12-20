# Event Alpha V6 research instructions

Extract Event_Alpha_V6.zip at the root of Codingbysid/backtesting so event_v6/run.py sits alongside scripts/ and src/ under the same repository root. Paste the following into Cursor Agent.

> Read event_v6/Cursor_V6.md. Execute prompts 1–3 sequentially in one session. Use the supplied runner, check it against the local V5 implementation and fix verified implementation errors only in event_v6. Preserve all original controls and thresholds. Run the experiments and tests, write the reports, and give me the decision and evidence. If an input is missing, complete all independent checks and name the exact blocker. No deployment, push, live edits, cache regeneration or performance tuning.

## Prompt 1 — Lock inputs and controls

Work locally. Inspect git status, HEAD, and repository instructions. Expected base is research/event-alpha-v5-sharpe at 56905841e31d010778ff8e441b12ceddfe768cae. Check differences against this revision if HEAD has moved. Preserve unrelated changes. Use a fresh local research/event-alpha-v6-selection branch from the verified V5 code. Never reset, stash, or overwrite user work. Leave V1, AWS, CCFA, shadow books, SQLite files, existing reports, V5 sources and caches unchanged. Use the existing project environment.

Require all six existing files under outputs/

- event_alpha/ohlcv_2016_2026.parquet
- event_alpha/sec_form4_purchases_2016_2026.parquet
- event_alpha_v5/universe_sp500.csv
- event_alpha_v5/ohlcv_sp500_2016_2026.parquet
- event_alpha_v5/sec_form4_purchases.parquet
- event_alpha_v5/earnings_8k.parquet

Inspect loader paths and use offline mode. Do not trigger network fallbacks. Verify calendar, coverage by quarter, missing dates, timestamp handling around market close and filing availability. Identify any differences in SEC matching, amendments or issuer coverage. Check S1 date-added filters and disclose survivorship, missing membership history and delistings. Inspect the source of S2 timestamps and verify that the return used is observable when the signal is made. Flag stale or forward-filled prices. Report missing coverage explicitly. Save protocol, input provenance, code hashes, and git revision in a new reports/event_v6/ run directory before examining new results.

Run from the repo root

```bash
python -m pytest -q tests/event_alpha/test_v5_alpha.py event_v6
python -m event_v6.run --out outputs/event_v6/run_001
```

Choose a new run ID if necessary. The second command executes prompt 2 after the automatic checks. Require V5_A 1,168 funded entries over 572 ISO weeks, SR ~0.998, CAGR ~8.99%, DD ~−13.34% and V5_0 1,043 entries, SR ~0.989, CAGR ~8.88%, DD ~−11.23%. Compare against the original V5 CSV and daily returns if available. On drift, diagnose data version, configuration, price alignment, generator signatures and rounding. Do not loosen tolerances. If the S1 or S4 generators differ, isolate the generator change in an additional bridge control before attributing results. A failed reconciliation blocks strategy conclusions.

## Prompt 2 — Run independent experiments

Preserve V5 next-open fills, 60/20/20 session holds, 8% volatility target, capacity, position limits, 15 bps per side, resizing and exit fees. No new leverage, residual hedge, ML, parameter sweep or stacking.

| Book | Compare against | Only intended change |
|---|---|---|
| anchor | V5_0 | Original control |
| B_refresh_gap | anchor | Refreshed Form 4, original gap |
| A_V5A | B_refresh_gap | Earnings reaction replaces gap |
| C_percentile | A_V5A | Rank within sleeve using all earlier candidates, including rejects. First 20 prior observations use neutral 0.5 until available. Midrank ties. No same-day updates |
| D_S1_only_expansion | A_V5A | Append eligible incremental S1 names from the wider union. Preserve core S1, S2 and S4 |
| E_sector | A_V5A | Require S2 stock minus sector ETF return ≥2 percentage points |
| F_sector_vol | A_V5A | Require S2 excess ≥1.5 times prior 20-session stock volatility |

E and F are separate additional filters on the existing post-cooldown S2 candidates. Both retain the original minimum reaction and ranking. These are fixed research hypotheses. Report raw and funded counts for each. Verify no changes to any other candidates. Compare C versus A funded identities using sleeve, ticker and entry date. Report S2 additions and losses, capacity rejections and number of multi-sleeve days. Prior diagnostics of 73 dropped, 80 added and S2 moving from 533 to 578 are context only. Explain differences in warm-up, ties or ranking history. Distinguish skipped duplicate holdings from capacity rejects. For D, report the incremental S1 capital-days, P&L and displaced core trades.

Reconcile daily applied weights to replay P&L including every entry, resize and exit. Check missing opens including skipped entries. Any invalid active price blocks that comparison. Inspect final liquidation and simultaneous rolls. Report per-lot net P&L divided by entry notional separately from contribution divided by entry NAV. Later resizing affects this measure. Show portfolio CAGR and drawdown including initial NAV. Use only funded lots and include zero weeks. Show same-ticker overlaps and rolls separately.

## Prompt 3 — Validate and decide

Use unrounded metrics. Report each goal separately. The preferred band is 1.50–2.00 funded entries per ISO week. Also show minimum-only ≥1.50/week. Target net Sharpe ≥1.50 using the existing V5 daily convention, max drawdown magnitude ≤15%, CAGR ≥10% with 15% a stretch. Show positive net expectancy and positive 1.5× cost Sharpe as extra robustness checks. The runner's two all flags include these checks. Report how many complete calendar years exceeded 10% and 15%. CAGR does not imply a yearly floor.

Review comparison.csv, daily.csv, per-book candidates, changes, lots, sleeves and weeks. Include 1.5× and 2× costs, one-session delay, weekly distribution, longest drought, annual results and the 2025–26 slice. That slice has already been examined. Label all results retrospective. Report paired Sharpe deltas with the supplied 2,000 paired circular block bootstrap draws of 20 sessions, seed 42. These intervals are exploratory and unadjusted for multiple tests. Disclose uncertainty when zero is inside. For any promising variant check ex-best-five by removing the five largest P&L contributions from daily attribution with weights frozen. Label this a sensitivity check. Never optimize on those results.

Run the full available repository test suite including event_v6. Record commands, failures and skipped tests. Write DECISION.md, DATA_AUDIT.md, ALLOCATION.md, and comparison.csv in the new report directory. Keep large outputs and private caches local. Show git status and verify no protected changes. Return the gate table, the best supported finding, what to reject and whether a separate prospective shadow test is justified. If none qualify, say so and freeze the evidence. Do not silently relax targets or promote any book.
