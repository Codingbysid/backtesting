"""Causal forecast state machine."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

import pandas as pd


@dataclass
class ForecastState:
    status: str = "EMPTY"
    active: dict | None = None


def _ts(value):
    stamp = pd.to_datetime(value, utc=True, errors="coerce")
    if pd.isna(stamp):
        raise ValueError("Invalid timestamp")
    return stamp


def update_state(state, record):
    kind = record["classification"]
    if kind == "WITHDRAWAL":
        state.status = "WITHDRAWN"
        state.active = None
        return None
    if kind in {"AMBIGUOUS_MATERIAL_UPDATE", "REJECTED_CONFLICT", "AMBIGUOUS_GUIDANCE"}:
        state.status = "BLOCKED"
        state.active = None
        return None
    if kind == "REAFFIRMATION":
        return None
    if kind != "ACCEPTED_ANNUAL_FORECAST":
        return None
    previous = state.active if state.status == "ACTIVE" else None
    if previous is not None and _ts(record["known_at"]) <= _ts(previous["known_at"]):
        raise ValueError("Non-causal forecast chronology")
    state.status = "ACTIVE"
    state.active = record
    if previous is None:
        return None
    old = Decimal(str(previous["guidance_midpoint"]))
    new = Decimal(str(record["guidance_midpoint"]))
    if not old.is_finite() or not new.is_finite():
        raise ValueError("Invalid guidance midpoint")
    return {
        "issuer_id": record["issuer_id"],
        "accession_number": record["accession_number"],
        "metric": record["metric"],
        "period_end": record["period_end"],
        "reporting_scope": record.get("reporting_scope"),
        "previous_midpoint": str(old),
        "current_midpoint": str(new),
        "change": str(new - old),
        "direction": "UP" if new > old else "DOWN" if new < old else "UNCHANGED",
        "known_at": record["known_at"],
    }


def identity(row):
    return (
        row.get("issuer_id"), row.get("metric"), row.get("period_end"), row.get("period_type"),
        row.get("currency"), row.get("reporting_scope"), row.get("accounting_basis"),
        row.get("per_share_basis"), row.get("metric_definition"),
    )


def build_history(records):
    states = {}
    revisions = []
    # Group equal timestamps. Do not order equal timestamps by accession.
    ordered = sorted(records, key=lambda row: str(row.get("known_at") or ""))
    groups = []
    for row in ordered:
        if not groups or str(groups[-1][0].get("known_at")) != str(row.get("known_at")):
            groups.append([row])
        else:
            groups[-1].append(row)
    for group in groups:
        pending = []
        for row in group:
            key = identity(row)
            state = states.setdefault(key, ForecastState())
            # Snapshot state before the equal-timestamp group is applied.
            pending.append((key, state, row, ForecastState(state.status, state.active)))
        for key, state, row, before in pending:
            working = ForecastState(before.status, before.active)
            try:
                change = update_state(working, row)
            except ValueError:
                continue
            states[key] = working
            if change:
                revisions.append(change)
    return {"revisions": revisions, "states": states}


def joint_raises(revisions):
    grouped = defaultdict(set)
    for row in revisions:
        if row.get("direction") != "UP":
            continue
        key = (row["issuer_id"], row["accession_number"], row["period_end"], row.get("reporting_scope"))
        grouped[key].add(row["metric"])
    return [key for key, metrics in grouped.items() if {"REVENUE", "EPS"}.issubset(metrics)]
