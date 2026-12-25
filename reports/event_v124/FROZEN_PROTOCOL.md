# Event Alpha V12.4 — Frozen Human Diagnostic Protocol

Frozen on 2026-12-25 before human labels exist.

## Base

- Base commit: `c426bc226b7f0b5461b4c0f45e4e344baadb7fb8`
- Branch: `research/event-alpha-v12-4-human-audit`
- Seed: `1212026`
- Parser logic is frozen. V12.4 does not rewrite extraction.
- No new SEC downloads. Cached exhibits only.

## Scope

The review sample is development-only. Previously observed validation issuers are excluded. Diagnostic labels do not count toward formal extraction validation.

Formal gates remain unchanged:

- At least 60 independently reviewed records.
- At least 60 accepted validation predictions reviewed.
- Precision at least 0.95.
- Complete-record accuracy at least 0.90.

Those metrics remain UNMEASURED.

## Regression matching

Every V12.2 accepted annual forecast is matched to V12.3 by issuer, accession, metric, and canonical numeric bounds. Prediction IDs are not assumed stable. A V12.2 acceptance is not treated as correct until a human reviews the source.

## Sample

Up to 20 development cards, diversified by issuer and accession, seed 1212026:

- Prior V12.2 accepted forecasts, including the V12.3 accepted forecast when eligible.
- Plausible annual revenue misses.
- Plausible annual diluted EPS misses.
- Same-issuer same-period pairs, kept together.
- Document-level discovery misses.
- Historical false-positive controls where available.

Sampling categories are hidden from the reviewer. The queue fingerprint is frozen before labeling. A queue with saved labels is not regenerated in place.

## Stopping rules

These triage rules are frozen before labels:

- Fewer than 15 decisive reviews: `HUMAN_REVIEW_REQUIRED`.
- One targeted repair only if at least three confirmed misses share one repairable mechanism across at least two issuers, with sufficient causal evidence.
- Validation-expansion candidate only if genuine annual guidance exists, at least two human-confirmed comparable pairs exist, and no systemic defect dominates.
- Otherwise, after a sufficient review with no recurring deterministic error and insufficient comparable evidence: `PAUSE_GUIDANCE_RESEARCH`.

Twenty purposive examples cannot permanently reject the economic hypothesis. They can justify pausing further parser work.

## Boundaries

No returns, no portfolio simulation, no parser rewrite, no fabricated labels. S13, S14, and S15 remain paused.
