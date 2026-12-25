"""Frozen diagnostic stopping rules. Not formal extraction validation."""

from collections import defaultdict


def engineering_decision(decisive_reviews, confirmed_misses, confirmed_pairs, integrity_ok, unresolved_systemic_defect):
    if not integrity_ok:
        return "DATA_BLOCKED"
    if decisive_reviews < 15:
        return "HUMAN_REVIEW_REQUIRED"
    issuers = defaultdict(set)
    evidence = defaultdict(set)
    for miss in confirmed_misses:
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
