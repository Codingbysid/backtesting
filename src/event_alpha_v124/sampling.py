"""Deterministic development-only diagnostic sample."""

from __future__ import annotations

import hashlib

SEED = 1212026


def stable_order(value):
    return hashlib.sha256(f"{SEED}:{value}".encode()).hexdigest()


def diversified_sample(rows, limit, used_evidence=None, issuer_counts=None):
    seen = set(used_evidence) if used_evidence is not None else set()
    counts = dict(issuer_counts) if issuer_counts is not None else {}
    chosen = []
    remaining = [row for row in rows if row["evidence_id"] not in seen and row["partition"] == "development"]
    while remaining and len(chosen) < limit:
        remaining.sort(key=lambda row: (counts.get(row["issuer_id"], 0), stable_order(row["evidence_id"])))
        row = remaining.pop(0)
        if row["evidence_id"] in seen:
            continue
        chosen.append(row)
        seen.add(row["evidence_id"])
        issuer = row["issuer_id"]
        counts[issuer] = counts.get(issuer, 0) + 1
    return chosen
