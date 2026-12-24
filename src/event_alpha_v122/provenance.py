"""V12.2 provenance and label-integrity helpers."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

SEED = 1212026
PARSER_VERSION = "12.2.0"
MANIFEST_HASH = "afb745221bf6e3e39dd151b2b24401c5ec74f623b5ac6baa3babd2d24f47f88c"


def stable_hash(data):
    payload = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def fingerprint(payload):
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def issuer_split(issuers):
    issuers = sorted(set(str(x).zfill(10) for x in issuers))
    ordered = sorted(issuers, key=lambda x: stable_hash([SEED, x]))
    n_validation = max(1, round(len(ordered) / 3))
    validation = set(ordered[:n_validation])
    return {issuer: ("validation" if issuer in validation else "development") for issuer in ordered}


def evidence_id(cik, accession, document_sha256, source_locator):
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


def label_compatible(label, prediction, manifest_hash):
    required = ("evidence_id", "prediction_id", "document_sha256", "parser_version")
    return (
        all(label.get(key) and label.get(key) == prediction.get(key) for key in required)
        and label.get("manifest_hash") == manifest_hash
    )
