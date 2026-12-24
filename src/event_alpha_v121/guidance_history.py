"""Causal guidance history for V12.1."""

from __future__ import annotations

from decimal import Decimal

KEYS = (
    "issuer_id",
    "metric",
    "period_end",
    "period_type",
    "currency",
    "reporting_scope",
    "accounting_basis",
    "per_share_basis",
    "metric_definition",
)


def revision_values(previous, current):
    if previous is None or current is None:
        return None
    if previous["known_at"] >= current["known_at"]:
        return None
    for key in KEYS:
        if not previous.get(key) or not current.get(key):
            return None
        if previous[key] != current[key]:
            return None
    old = Decimal(str(previous["guidance_midpoint"]))
    new = Decimal(str(current["guidance_midpoint"]))
    if not old.is_finite() or not new.is_finite():
        return None
    return {
        "old_midpoint": old,
        "new_midpoint": new,
        "absolute_change": new - old,
        "relative_change": ((new - old) / abs(old) if old != 0 else None),
        "direction": ("UP" if new > old else "DOWN" if new < old else "UNCHANGED"),
    }


def _key(row):
    return tuple(str(row.get(key) or "") for key in KEYS)


def build_history(records, asof=None):
    ordered = sorted(records, key=lambda row: (str(row.get("known_at") or ""), str(row.get("accession_number") or ""), str(row.get("source_locator") or "")))
    active = {}
    blocked = set()
    seen_accession = set()
    revisions = []
    rejected = []
    for row in ordered:
        known = str(row.get("known_at") or "")
        if not known or known in {"NaT", "None", "nan"}:
            rejected.append({**row, "reject_reason": "UNKNOWN_ACCEPTANCE"})
            continue
        if asof is not None and known > str(asof):
            rejected.append({**row, "reject_reason": "FUTURE_ACCEPTANCE"})
            continue
        role = str(row.get("guidance_role") or "")
        if role in {"PREVIOUS", "ACTUAL", "CONSENSUS", "HISTORICAL"}:
            rejected.append({**row, "reject_reason": f"ROLE_{role}"})
            continue
        if str(row.get("confidence_class")) != "HIGH_CONFIDENCE" and role != "WITHDRAWN":
            key = _key(row)
            if all(key):
                blocked.add(key)
            rejected.append({**row, "reject_reason": "AMBIGUOUS_UPDATE"})
            continue
        accession_key = (str(row.get("accession_number")),) + _key(row) + (str(row.get("guidance_midpoint")), str(role))
        if accession_key in seen_accession:
            rejected.append({**row, "reject_reason": "DUPLICATE_DISCLOSURE"})
            continue
        # Conflicting current values for the same key inside one accession.
        conflict = [
            other
            for other in ordered
            if other.get("accession_number") == row.get("accession_number")
            and _key(other) == _key(row)
            and other.get("guidance_role") in {"CURRENT", "REAFFIRMED"}
            and str(other.get("guidance_midpoint")) != str(row.get("guidance_midpoint"))
            and other.get("confidence_class") == "HIGH_CONFIDENCE"
        ]
        if conflict and role in {"CURRENT", "REAFFIRMED"}:
            blocked.add(_key(row))
            rejected.append({**row, "reject_reason": "CONFLICTING_ACCESSION"})
            continue
        seen_accession.add(accession_key)
        key = _key(row)
        if role == "WITHDRAWN":
            active.pop(key, None)
            blocked.discard(key)
            rejected.append({**row, "reject_reason": "WITHDRAWN"})
            continue
        if key in blocked:
            rejected.append({**row, "reject_reason": "BLOCKED_BY_AMBIGUOUS_UPDATE"})
            continue
        previous = active.get(key)
        if previous is not None:
            change = revision_values(previous, row)
            if change is not None:
                revisions.append(
                    {
                        "issuer_id": row.get("issuer_id"),
                        "metric": row.get("metric"),
                        "period_end": row.get("period_end"),
                        "accession_number": row.get("accession_number"),
                        "known_at": known,
                        **{k: (str(v) if isinstance(v, Decimal) else v) for k, v in change.items()},
                    }
                )
        active[key] = row
    return {"revisions": revisions, "rejected": rejected, "active": list(active.values())}
