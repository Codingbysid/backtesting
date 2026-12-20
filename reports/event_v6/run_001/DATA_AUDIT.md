# Event Alpha V6 — Data Audit

Retrospective research. Inputs were read from the existing offline caches. No cache was regenerated and no network fallback ran.

## Provenance

Base revision `56905841e31d010778ff8e441b12ceddfe768cae`. Working branch `research/event-alpha-v6-selection`. File hashes are in `provenance.json`.

| Input | Role |
|---|---|
| `outputs/event_alpha/ohlcv_2016_2026.parquet` | Original 121-name prices |
| `outputs/event_alpha/sec_form4_purchases_2016_2026.parquet` | Original Form 4 purchases |
| `outputs/event_alpha_v5/universe_sp500.csv` | Current S&P 500 plus three original-only names |
| `outputs/event_alpha_v5/ohlcv_sp500_2016_2026.parquet` | Wider price panel |
| `outputs/event_alpha_v5/sec_form4_purchases.parquet` | Refreshed Form 4 purchases |
| `outputs/event_alpha_v5/earnings_8k.parquet` | SEC 8-K item 2.02 filings |

## Calendar

The 121-name cache contains 2,754 dated rows from 2016-01-04 through 2026-12-15. The 2026-12-15 SPY open and close are missing, so the V5 evaluation calendar has 2,753 sessions and ends on 2026-12-14. The wider V5 cache has a valid SPY bar on 2026-12-15 and 2,754 sessions. Both calendars span 572 ISO weeks.

V6 maps earnings timestamps on the wider V5 calendar, matching the V5_A construction, and scores every book on the 121-name session calendar. The supplied loader originally required the two calendars to be identical. That check would have blocked the V5 reproduction, so it was corrected in `event_v6/run.py` before the successful run.

## Form 4

Original cache: 3,773 purchases, 112 tickers, signal dates 2016-01-07 through 2026-03-20, filing dates through 2026-03-19, 98.49% exact acceptance timestamps, 41 amendments.

Refreshed cache: 16,415 purchases, 463 tickers, signal dates 2016-01-05 through 2026-10-01, filing quarters 2016Q1 through 2026Q3, 95.27% exact acceptance timestamps, 777 rows without an exact timestamp, 193 amendments. The V5 build manifest records all quarters through 2026Q3 as present. 2026Q4 is unpublished.

Causal rule, unchanged: acceptance before 15:45 ET on a trading day can signal that day. Later acceptance, a weekend, or a holiday moves to the next trading day. A missing timestamp uses the next trading day after the filing date. Median refreshed lag from filing date to signal date is 1 day.

The original and refreshed files differ in issuer coverage, amendment count, and timestamp completeness. `B_refresh_gap` is the control that isolates the refreshed Form 4 file while keeping the original gap sleeve.

## Earnings timestamps

34,874 filings, 500 tickers, all inside the 506-name universe. Forms: 34,634 8-K and 240 8-K/A. Every row has an acceptance timestamp. Filing dates in the cache run from 2004-08-25 through 2026-12-18; only filings whose causal signal date falls on the evaluation calendar can trade.

S2 earnings reaction is the signal-day close-to-close return. The filing is known by that close under the 15:45 ET rule, and the book enters at the next open. The return is observable when the signal is made. Sector filters use the same signal-day close-to-close stock and sector-ETF returns. The volatility filter uses the prior 20 sessions only.

## Universe, membership, and prices

Universe file: 506 names, 503 current S&P 500 members and 3 original-only names (`AVB`, `EA`, `EQR`). Those three have no Wikipedia date-added and no usable close history in the wider cache. They remain in the original 121-name book only when that cache has prices; `AVB`, `EA`, and `EQR` are fully missing there as well. `DOW` is missing 29.3% of 121-name closes, consistent with a later listing rather than a filled series.

Date-added filter blocks a wider-universe name before its Wikipedia add date. Missing add dates stay eligible. This is not a historical membership file. Names that left the index are absent. Delistings are not reconstructed. Survivorship bias remains.

Wider closes are missing mainly before listing: recent additions such as `RDDT`, `GEV`, and `COIN` have large leading gaps. Median missing-close share across the 506 names is 0. No price was forward-filled by the loader. Repeated unchanged closes are present, notably `SW` (1,294 sessions), `FERG` (892), and `AMCR` (777). Those repeats are disclosed as possible stale prints; they were not repaired.

## Execution checks

Funded-lot reconciliation matched daily net returns for every completed book. No funded lot had a missing or non-positive active open. No candidate was skipped for a bad entry open. Seven candidates in every 121-name book could not enter because the next open would fall on or after the final liquidation bar. Same-sleeve ticker collisions were zero on every book. Capacity rejects are therefore capacity rejects, not hidden duplicate skips.

## Implementation notes

The first `run_001` attempt reproduced the early books and then stopped on `D_S1_only_expansion`. The wider panel stores prices as float32, while the 121-name panel stores float64. Replay promotes each open with `float()` before computing the return. Reconstruction now casts opens to float64 so the accounting check uses the same prices. The failed attempt wrote no comparison table. The incomplete output directory was removed and the seven books were rerun.
