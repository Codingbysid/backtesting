# Event Alpha V12 — Extraction Quality Audit

## Real-Filing Extraction Counts (Unvalidated Until Human Review)

| Metric | Count |
|---|---:|
| Total extracted candidate records | `281` |
| `HIGH_CONFIDENCE` | `23` |
| `AMBIGUOUS` | `258` |
| `VERIFIED` (human-confirmed) | `0` |
| Comparable revisions aligned | `3` |
| Rejected pre-history comparisons | `265` |

## Metric Breakdown

| Metric | Count |
|---|---:|
| `CAPEX` | `12` |
| `EPS` | `90` |
| `OPERATING_MARGIN` | `6` |
| `REVENUE` | `168` |
| `UNKNOWN` | `5` |

## Action Breakdown

| Action | Count |
|---|---:|
| `GUIDED` | `137` |
| `RAISED` | `135` |
| `REAFFIRMED` | `2` |
| `UPDATED` | `2` |
| `WITHDRAWN` | `5` |

## Synthetic Fixture Validation (Unit-Level Only — NOT Real-Filing Precision)

| Check | Value |
|---|---:|
| Fixtures | `8` |
| Precision | `1.0` |
| Recall | `1.0` |
| F1 | `1.0` |
| Metric accuracy | `1.0` |
| Accounting-basis accuracy | `1.0` |
| Fiscal-period accuracy | `1.0` |
| Numeric endpoint accuracy | `1.0` |
| Exact complete-record accuracy | `1.0` |

## Independent Human Review Status

- Status: **`HUMAN_REVIEW_REQUIRED`**
- Independently labeled real rows: `0`
- Measured real-filing precision: `UNMEASURED`
- Review sheet (local gitignored): `/Users/siddharthgupta/Downloads/Documents/word qaunt/outputs/event_v12/REVIEW_REQUIRED.csv`
- Required human columns: `human_is_valid_guidance`, `human_metric`, `human_accounting_basis`, `human_period_type`, `human_fiscal_year`, `human_low`, `human_high`, `human_action`, `human_reviewer`, `human_notes`.

No LLM-generated or self-generated labels were used as ground truth. Downstream return backtesting and 1,000-document expansion are **halted** until independent human verification clears `>= 95%` precision and `>= 90%` exact complete-record accuracy.
