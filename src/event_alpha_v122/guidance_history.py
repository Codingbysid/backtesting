"""Causal revision history over accepted annual forecasts."""

from __future__ import annotations

from decimal import Decimal

KEYS = (
    "issuer_id", "metric", "period_end", "period_type", "currency",
    "reporting_scope", "accounting_basis", "per_share_basis", "metric_definition",
)
DEDUP = KEYS + ("accession_number", "guidance_low", "guidance_high", "guidance_role")


def revision_values(previous, current):
    if previous is None or current is None:
        return None
    if str(previous["known_at"]) >= str(current["known_at"]):
        return None
    for key in KEYS:
        if not previous.get(key) or not current.get(key) or previous.get(key) != current.get(key):
            return None
    old = Decimal(str(previous["guidance_midpoint"]))
    new = Decimal(str(current["guidance_midpoint"]))
    if not old.is_finite() or not new.is_finite():
        return None
    return {
        "old_midpoint": str(old),
        "new_midpoint": str(new),
        "absolute_change": str(new - old),
        "direction": "UP" if new > old else "DOWN" if new < old else "UNCHANGED",
    }


def _key(row):
    return tuple(str(row.get(key) or "") for key in KEYS)


def deduplicate(records):
    kept = []
    rejected = []
    groups = {}
    for row in records:
        key = tuple(str(row.get(field) or "") for field in DEDUP)
        groups.setdefault(key, []).append(row)
    conflict_keys = {}
    for row in records:
        ident = tuple(str(row.get(field) or "") for field in KEYS + ("accession_number", "guidance_role"))
        conflict_keys.setdefault(ident, set()).add((str(row.get("guidance_low")), str(row.get("guidance_high"))))
    seen = set()
    for row in records:
        ident = tuple(str(row.get(field) or "") for field in KEYS + ("accession_number", "guidance_role"))
        if len(conflict_keys.get(ident, ())) > 1 and row.get("classification") == "ACCEPTED_ANNUAL_FORECAST":
            rejected.append({**row, "classification": "REJECTED_CONFLICT"})
            continue
        key = tuple(str(row.get(field) or "") for field in DEDUP)
        if key in seen:
            rejected.append({**row, "classification": "REJECTED_DUPLICATE", "corroborating": True})
            continue
        seen.add(key)
        kept.append(row)
    return kept, rejected


def build_history(records, asof=None):
    ordered = sorted(records, key=lambda row: (str(row.get("known_at") or ""), str(row.get("accession_number") or "")))
    active = {}
    blocked = set()
    revisions = []
    events = {"reaffirmations": 0, "withdrawals": 0, "first_time": 0, "cuts": 0, "raises_revenue": 0, "raises_eps": 0}
    rejected = []
    for row in ordered:
        known = str(row.get("known_at") or "")
        if not known:
            rejected.append({**row, "reject_reason": "UNKNOWN_ACCEPTANCE"})
            continue
        if asof is not None and known > str(asof):
            rejected.append({**row, "reject_reason": "FUTURE_ACCEPTANCE"})
            continue
        classification = row.get("classification")
        key = _key(row)
        if classification == "WITHDRAWAL":
            active.pop(key, None)
            events["withdrawals"] += 1
            continue
        if classification == "AMBIGUOUS_GUIDANCE":
            if all(key):
                blocked.add(key)
            continue
        if classification == "REAFFIRMATION":
            events["reaffirmations"] += 1
            continue
        if classification != "ACCEPTED_ANNUAL_FORECAST":
            continue
        if key in blocked:
            rejected.append({**row, "reject_reason": "BLOCKED_BY_AMBIGUOUS_UPDATE"})
            continue
        previous = active.get(key)
        if previous is None:
            events["first_time"] += 1
        else:
            change = revision_values(previous, row)
            if change:
                revisions.append({**change, "issuer_id": row.get("issuer_id"), "metric": row.get("metric"), "accession_number": row.get("accession_number"), "period_end": row.get("period_end"), "known_at": known})
                if change["direction"] == "UP" and row.get("metric") == "REVENUE":
                    events["raises_revenue"] += 1
                if change["direction"] == "UP" and row.get("metric") == "EPS":
                    events["raises_eps"] += 1
                if change["direction"] == "DOWN":
                    events["cuts"] += 1
        active[key] = row
    joint = 0
    ups = {(row["issuer_id"], row["accession_number"], row["metric"]) for row in revisions if row.get("direction") == "UP"}
    accessions = {(issuer, accession) for issuer, accession, metric in ups}
    for issuer, accession in accessions:
        if (issuer, accession, "REVENUE") in ups and (issuer, accession, "EPS") in ups:
            joint += 1
    events["joint_raises"] = joint
    return {"revisions": revisions, "events": events, "rejected": rejected, "active": list(active.values())}
