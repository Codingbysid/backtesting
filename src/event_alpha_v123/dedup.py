"""Economic deduplication. Missing numbers are not equivalence."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation


def canonical_decimal(value):
    try:
        result = Decimal(str(value))
        if not result.is_finite():
            return None
        if result == 0:
            return "0"
        return format(result.normalize(), "f")
    except (InvalidOperation, ValueError, TypeError):
        return None


def economic_key(row):
    fields = (
        "issuer_id", "accession_number", "metric", "period_end", "period_type",
        "currency", "reporting_scope", "accounting_basis", "per_share_basis",
        "metric_definition", "guidance_role",
    )
    values = []
    for field in fields:
        value = row.get(field)
        if value is None:
            return None
        value = str(value).strip().upper()
        if value in {"", "NONE", "NAN", "NULL", "UNRESOLVED", "UNKNOWN", "<NA>"}:
            return None
        values.append(value)
    low = canonical_decimal(row.get("guidance_low"))
    high = canonical_decimal(row.get("guidance_high"))
    if low is None or high is None or Decimal(low) > Decimal(high):
        return None
    return tuple(values) + (low, high)


def source_key(row):
    return (str(row.get("evidence_id") or ""), str(row.get("source_locator") or ""))


def deduplicate(records):
    kept = []
    rejected = []
    seen_complete = {}
    seen_source = set()
    conflict_groups = {}
    for row in records:
        key = economic_key(row)
        if key is None:
            continue
        ident = key[:-2]
        conflict_groups.setdefault(ident, set()).add(key[-2:])
    for row in records:
        key = economic_key(row)
        if key is None:
            ident = source_key(row)
            if ident in seen_source and ident != ("", ""):
                rejected.append({**row, "classification": "REJECTED_DUPLICATE", "duplicate_kind": "IDENTICAL_SOURCE"})
                continue
            seen_source.add(ident)
            kept.append(row)
            continue
        ident = key[:-2]
        if len(conflict_groups.get(ident, ())) > 1:
            rejected.append({**row, "classification": "REJECTED_CONFLICT", "duplicate_kind": "CONFLICT"})
            continue
        if key in seen_complete:
            rejected.append({**row, "classification": "REJECTED_DUPLICATE", "duplicate_kind": "COMPLETE_ECONOMIC", "corroborating_locator": seen_complete[key]})
            continue
        seen_complete[key] = row.get("source_locator")
        kept.append(row)
    return kept, rejected
