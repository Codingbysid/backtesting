"""Frozen diagnostic stopping rules. Not formal extraction validation."""

from collections import defaultdict

REPAIRABLE_MECHANISMS = {
    "NUMERIC_ASSOCIATION_ERROR",
    "UNIT_ERROR",
    "CURRENCY_ERROR",
    "EXPLICIT_PERIOD_MISSED",
    "EXPLICIT_BASIS_MISSED",
    "EXPLICIT_METRIC_MISSED",
    "CURRENT_PREVIOUS_CONFUSION",
    "DUPLICATE_ERROR",
}


def qualifies_for_repair(error):
    return (
        error.get("mechanism") in REPAIRABLE_MECHANISMS
        and error.get("human_confirmed") is True
        and error.get("source_verified") is True
        and error.get("explicit_evidence") is True
        and error.get("causal_evidence") is True
        and error.get("requires_future_data") is False
    )


def engineering_decision(decisive_reviews, confirmed_misses, confirmed_pairs, integrity_ok, unresolved_systemic_defect):
    if not integrity_ok:
        return "DATA_BLOCKED"
    if decisive_reviews < 15:
        return "HUMAN_REVIEW_REQUIRED"
    issuers = defaultdict(set)
    evidence = defaultdict(set)
    for miss in confirmed_misses:
        if miss.get("mechanism") and not qualifies_for_repair(miss) and "human_confirmed" in miss:
            continue
        if not miss.get("deterministically_repairable"):
            continue
        if not miss.get("causal_evidence"):
            continue
        mechanism = miss["mechanism"]
        issuers[mechanism].add(miss["issuer_id"])
        evidence[mechanism].add(miss["evidence_id"])
    systematic = [
        mechanism
        for mechanism in evidence
        if len(evidence[mechanism]) >= 3 and len(issuers[mechanism]) >= 2
    ]
    if systematic:
        return "ONE_TARGETED_REPAIR_JUSTIFIED"
    if confirmed_pairs >= 2 and not unresolved_systemic_defect:
        return "VALIDATION_EXPANSION_CANDIDATE"
    return "PAUSE_GUIDANCE_RESEARCH"
