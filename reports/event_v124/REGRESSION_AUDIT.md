# V12.2 versus V12.3 regression audit

Prior accepted annual forecasts: 4
Match statuses: {"CONFLICTING_EVIDENCE": 3, "RECOVERED_DIFFERENT_LOCATION": 1}

A V12.2 acceptance is not treated as correct. Matching uses issuer, accession, metric, and canonical numeric bounds. Prediction IDs are not assumed stable.

| Issuer | Accession | Metric | V12.3 classification | Match status |
|---|---|---|---|---|
| CIK0000354950 | 0000354950-16-000056 | REVENUE | ACCEPTED_ANNUAL_FORECAST | RECOVERED_DIFFERENT_LOCATION |
| CIK0001053507 | 0001053507-17-000029 | REVENUE | REJECTED_CONFLICT | CONFLICTING_EVIDENCE |
| CIK0001053507 | 0001053507-19-000101 | REVENUE | REJECTED_CONFLICT | CONFLICTING_EVIDENCE |
| CIK0001053507 | 0001053507-25-000100 | REVENUE | REJECTED_CONFLICT | CONFLICTING_EVIDENCE |

One forecast was recovered at a different source location and remained accepted. Three forecasts were quarantined as conflicting evidence.

See `outputs/event_v124/regression_audit.csv` for the local audit table.
