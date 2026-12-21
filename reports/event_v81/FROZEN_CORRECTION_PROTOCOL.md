# Event Alpha V8.1 — Frozen Correction Protocol

Frozen on 2026-12-21 before any corrected V8.1 book result was computed.

## Revision

- Base branch: `research/event-alpha-v8-independent-research`
- Base commit: `6a953d2fb2d883d3903b5ea85117d17df64491e4`
- Working branch: `research/event-alpha-v9-physical-capital`
- Prior V7.2 and V8 source files and published reports remain unchanged.

## Purpose

V8 rejected idle-capital deployment after a sleeve-allocation residual. That residual can be zero while the physical account still holds cash inside an under-deployed sleeve. V8 also reused equity-benchmark expectancy for several combined books and estimated some ETF sleeve returns with constant target weights.

V8.1 corrects measurement and accounting. It does not search new parameters.

## Frozen controls

- Equity signals, holding periods, and applied equity weights are unchanged.
- Defensive universe remains TLT, IEF, GLD, DBC, UUP.
- 126-session trend and 63-session ETF volatility are unchanged.
- 8% portfolio volatility target. Maximum gross exposure 100%. No borrowing.
- Equity costs 15 bps per side. ETF costs 5 bps per side.
- Historical Treasury cash yield, 50 bp annual haircut, zero floor, ACT/365-366, point-in-time rates.
- Evaluation calendar remains 2016-01-04 through 2026-12-14.
- No machine learning, no new alpha, no parameter sweep, no leverage increase, no ETF expansion.

## Phase zero reproduction

Reproduce V72_4, V8_0, V8_1, V8_7 and V8_7_CASH from the frozen runners and compare the result with the committed comparison files and daily paths.

Tolerances:

- Sharpe and CAGR absolute difference at most 1e-8 against the committed V7.2 comparison.
- V8_7 and V8_7_CASH absolute Sharpe difference at most 1e-8 against the committed V8 comparison.
- Daily return path maximum absolute difference at most 1e-10 against the stored V7.2 daily file for V72_4, V8_0 and V8_1.

## Physical cash model

The account cash balance is the only cash balance. Reserved, unsettled and restricted balances are disjoint non-negative subsets of that cash balance. They are not subtracted twice. The current research account holds no reserved, unsettled or restricted cash, so those balances are zero unless a test sets them.

Deployable cash equals cash minus reserved cash, unsettled cash, restricted cash and estimated execution fees, floored at zero.

Physical cash weight equals account cash divided by NAV.

The legacy sleeve proxy equals `1 - equity_allocation - defensive_allocation`.

Internal sleeve cash equals sleeve allocation minus actual sleeve exposure. It is part of physical cash and is invisible to the legacy proxy whenever the sleeve allocations already sum to one.

Identity required on every session:

`equity holdings + ETF holdings + cash = NAV`

## Corrected ETF risk inputs

Standalone defensive returns used for allocation and idle-capital risk forecasts come from the existing share-based ETF account. Holdings drift between weekly transactions. Entry, rebalance and terminal liquidation costs are charged once. Cash interest is not credited inside the standalone ETF forecast return.

Constant-weight sleeve returns remain a diagnostic only. The isolated effect is the difference between the original combination built with share-account ETF returns and the same combination built with constant-weight ETF returns.

V8_0 and V8_1 reused V7.2 paths, and V7.2 already used share-account ETF returns. V81_1 is therefore expected to reproduce V8_1. A material difference is an accounting failure, not a new strategy.

## Event attribution

Each scored book receives its own event subledger from the applied holdings after allocation and risk controls.

A funded equity event requires positive applied notional at entry. Zero-weight events are not counted. Frequency uses the full ISO-week calendar, including zero-entry weeks.

Overlapping lots in the same ticker share that ticker's physical shares and fees in proportion to target notional. Transaction costs are not charged twice.

ETF episodes are separate from equity events.

Attributed equity net P&L, ETF net P&L and cash interest must reconcile to the change in NAV. Missing expectancy is `INCOMPLETE`.

## Corrected references

| Book | Definition |
|---|---|
| V81_0 | Equity-only portfolio with historical cash interest. Reproduces V72_4. |
| V81_1 | Original equal-risk equity and defensive combination with cash interest. Uses share-account ETF returns for allocation. |
| V81_2 | The same combination with zero cash yield. |
| V81_3 | Legacy idle-capital rule. Available cash is the sleeve-level proxy. Accounting and ETF risk inputs are corrected. |
| V81_4 | Idle-capital rule using actual deployable cash after the base combination is funded. |

V81_3 and V81_4 keep the original 50% deployment fraction and the 8% forecast volatility target. Two-sleeve covariance uses a 126-session lookback, at least 63 completed observations, 25% diagonal shrinkage, and only returns completed before the execution open.

If forecast risk already exceeds 8%, the idle increment is zero. The rule does not add risk above the target.

V81_4 measures deployable cash from the base target exposures before the overlay is added. Estimated overlay fees are reserved and are not treated as investable cash.

## Idle-capital decision rule

The idle-capital hypothesis remains open after V8. V8.1 does not promote a book. It records whether physical cash differs from the legacy proxy and whether V81_4 changes CAGR, Sharpe or turnover relative to V81_1 and V81_3.

## What this protocol does not decide

V9 portfolio construction is frozen in a later protocol, after the V8.1 correction is committed. No V9 performance may be inspected before that freeze.
