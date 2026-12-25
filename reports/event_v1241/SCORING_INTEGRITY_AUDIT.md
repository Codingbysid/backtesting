# V12.4.1 scoring integrity audit

The frozen 20-card development queue is unchanged. Formal extraction validation remains INSUFFICIENT_ACCEPTED_PREDICTIONS. Portfolio research remains PAUSED.

## Corrected rules

Comparable pairs now require the same issuer, metric, fiscal year, period end, currency, reporting scope, accounting basis, per-share basis, and metric definition. Both sides need a locked current, raised, lowered, or reaffirmed forecast, verified source evidence, explicit chronology, and a complete numeric range. Previous-only guidance is excluded. Simultaneous timestamps are excluded. Equivalent disclosures are deduplicated. Intervening withdrawals or unresolved updates block a comparison.

Three chronological forecasts produce at most two adjacent reviewed-card comparisons. Overlapping pairs do not count as two independent pairs. Reviewed-card adjacency is not treated as a verified full-history causal revision. Incomplete identity remains POTENTIAL_PAIR_ONLY.

BOTH creates separate revenue and EPS comparisons. TRUE_ACCEPTANCE requires the same metric and matching normalized bounds and identity fields. Incomplete human evidence is neither a correct nor an incorrect extraction. A rejected duplicate that still contains genuine guidance is not automatically an extraction error.

A miss is deterministically repairable only when a specific mechanism is human-confirmed, the source evidence is verified and explicit, the information was available at filing acceptance, and no future data are required. Source reconstruction alone is not repair evidence. Generic MISSED_GUIDANCE is not promoted to a repair mechanism. Three misses from one issuer cannot satisfy the cross-issuer threshold.

Missing source evidence fails closed. Unknown financial fields do not default to USD, GAAP, diluted, consolidated, or a current forecast.

## Remaining limitations

The diagnostic sample is enriched and development-only. Results are not population precision, recall, or formal validation. Reviewed-card pairs do not prove that no intervening disclosure exists outside the sample. Existing locked answers are not rewritten; missing newly required fields make the comparison incomplete unless an append-only amendment supplies them.
