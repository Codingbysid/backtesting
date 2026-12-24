# V12.1 validation audit

Status: `INSUFFICIENT_ACCEPTED_PREDICTIONS`

Independent human labels reviewed: 0
Accepted validation predictions in the frozen pilot: 0
Accepted validation predictions reviewed: 0
Required accepted validation reviews: 60
Shortfall versus the V12.1 accepted-prediction safeguard: 60

Measured precision: UNMEASURED
Complete-record accuracy: UNMEASURED
Precision CI95: (None, None)
Exact-accuracy CI95: (None, None)
Revenue complete-record accuracy: UNMEASURED
EPS complete-record accuracy: UNMEASURED
Document-level recall: UNMEASURED
Candidate recall: UNMEASURED
Issuer concentration is reported only after independent labels exist. Issuer-clustered observations are not treated as independent.

The original V12 minimum remains 60 independently reviewed records. V12.1 separately requires 60 reviewed accepted validation predictions before a validation claim.

Synthetic fixtures are not empirical accuracy. Candidate counts are not accuracy. Oversampled ambiguity rows are diagnostic only.

If the frozen validation partition has fewer than 60 accepted predictions, a later validation-only SEC sample is required and is not fetched here. Proposal: keep the frozen validation CIKs, add later verified EX-99.1 earnings exhibits for those issuers in accession order, keep every document from an issuer in the validation partition, and stop when 60 accepted validation predictions exist or the issuer set is exhausted. Development issuers are not used to fill the validation gate.

Review queue rows: 30
Zero-detection verified exhibits queued for recall review: 5
