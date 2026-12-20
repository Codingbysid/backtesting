# Event Alpha V6 — Frozen Protocol

Frozen on 2026-12-20 before any V6 strategy result was computed.

Base revision: `56905841e31d010778ff8e441b12ceddfe768cae` on `research/event-alpha-v5-sharpe`.
Working branch: `research/event-alpha-v6-selection`.
Provenance hashes: `provenance.json`.

## Objective

Improve the risk-adjusted performance of Event Alpha V5_A through signal selection and capital allocation. Challengers are tested independently. No stacking, leverage increase, residual hedge, machine learning, or parameter sweep.

## Frozen gates

Report each gate separately. Do not relax a miss into a pass.

- Net Sharpe `>= 1.50` on the existing V5 daily convention.
- Funded entries per ISO week `>= 1.50`, including zero weeks.
- Preferred frequency band `1.50` to `2.00` inclusive.
- Net CAGR `>= 10%`. Stretch CAGR `>= 15%`.
- Maximum drawdown magnitude `<= 15%`, measured from the running peak of NAV starting at 1.
- Positive net expectancy.
- Positive Sharpe at `1.5x` transaction costs.
- The repeatedly examined `2025-01-01` onward slice is retrospective, not untouched out-of-sample evidence.

## Controls and books

| Book | Reference | Only intended change |
|---|---|---|
| `anchor` | V5_0 | Original 121-name Form 4, gap, and pullback control |
| `B_refresh_gap` | anchor | Refreshed Form 4, original gap |
| `A_V5A` | B_refresh_gap | Earnings reaction replaces the gap sleeve |
| `C_percentile` | A_V5A | Causal within-sleeve percentile rank |
| `D_S1_only_expansion` | A_V5A | Incremental S1 names from the wider universe |
| `E_sector` | A_V5A | S2 requires stock minus sector ETF return `>= 2` percentage points |
| `F_sector_vol` | A_V5A | S2 excess `>= 1.5` times prior 20-session stock volatility |

Execution remains next open, holds of 60/20/20 sessions, 8% volatility target, 15 bps per side, 10% name cap, 30% sector cap, 15 concurrent lots, and no leverage above 1.

## Reconciliation

`anchor` must reproduce 1,043 funded entries, Sharpe about 0.989, CAGR about 8.88%, and drawdown about -11.23%.
`A_V5A` must reproduce 1,168 funded entries over 572 ISO weeks, Sharpe about 0.998, CAGR about 8.99%, and drawdown about -13.34%.
Tolerances are not loosened. A failed reconciliation blocks strategy conclusions.

## Calendar note recorded before results

The 121-name price cache has no valid SPY bar on 2026-12-15, so V5_0 and V5_A were scored on sessions through 2026-12-14. The wider V5 cache includes 2026-12-15. V6 maps earnings timestamps on the wider V5 calendar, matching V5_A, and evaluates every book on the 121-name session calendar so paired comparisons share one path.

## Implementation review recorded before results

The supplied runner was checked against the V5 generators, loaders, cost model, and replay. One verified loader error was corrected in `event_v6/run.py`: the original calendar-equality check would have blocked the V5 reproduction. No V5 source, cache, V1, AWS, CCFA, or shadow file is part of this experiment.
