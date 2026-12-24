# V12.2 root-cause audit

The V12.1 candidate explosion was an admission failure, not a recall gain.

- 11,200 of 12,272 candidates, 91.26%, came from table cells.
- Median stored excerpt length was 5 characters, consistent with isolated numeric cells.
- 12,132 candidates lacked a numeric range.
- 11,782 candidates had no inferred forward-looking evidence in the stored excerpt or headings.
- 10,244 candidates had guidance role UNRESOLVED.
- 255 records were RECONCILIATION_ONLY and were omitted from the high-confidence and ambiguous totals.
- 37 documents produced more than 100 candidates each. The largest document produced 830.

These diagnostics are inferred from stored V12.1 fields. They are not independently verified extraction errors.

V12.2 admits a candidate only from a prospective region and takes numeric values only from the local cell or sentence.
