"""Deterministic provenance helpers for V12.1 extraction validation."""

import hashlib
import json
from pathlib import Path

SEED = 1212026
PARSER_VERSION = "12.1.0"


def stable_hash(data):
    payload = json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def issuer_split(issuers):
    issuers = sorted(set(str(x).zfill(10) for x in issuers))
    ordered = sorted(
        issuers,
        key=lambda x: stable_hash([SEED, x]),
    )
    n_validation = max(1, round(len(ordered) / 3))
    validation = set(ordered[:n_validation])
    return {
        issuer: (
            "validation" if issuer in validation
            else "development"
        )
        for issuer in ordered
    }


def evidence_id(
    cik,
    accession,
    document_sha256,
    source_locator,
):
    return stable_hash({
        "cik": str(cik).zfill(10),
        "accession": str(accession),
        "document_sha256": document_sha256,
        "source_locator": source_locator,
    })


def prediction_id(evidence_key, prediction):
    return stable_hash({
        "evidence_id": evidence_key,
        "parser_version": PARSER_VERSION,
        "prediction": prediction,
    })
