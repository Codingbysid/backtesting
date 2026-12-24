"""V12.3 fingerprints and issuer split."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

SEED = 1212026
PARSER_VERSION = "12.3.0"


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fingerprint(data):
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def manifest_fingerprint(records):
    canonical = []
    for row in records:
        canonical.append({
            "cik": str(row["cik"]).zfill(10),
            "accession": str(row["accession_number"]),
            "document_sha256": str(row["document_sha256"]),
            "known_at": str(row["known_at"]),
            "partition": str(row["partition"]),
        })
    canonical.sort(key=lambda x: (x["cik"], x["accession"], x["document_sha256"]))
    return fingerprint(canonical)


def issuer_split(issuers):
    issuers = sorted(set(str(x).zfill(10) for x in issuers))
    ordered = sorted(issuers, key=lambda x: fingerprint([SEED, x]))
    n_validation = max(1, round(len(ordered) / 3))
    validation = set(ordered[:n_validation])
    return {issuer: ("validation" if issuer in validation else "development") for issuer in ordered}


def evidence_id(cik, accession, document_sha256, source_locator):
    return fingerprint({
        "cik": str(cik).zfill(10),
        "accession": str(accession),
        "document_sha256": document_sha256,
        "source_locator": source_locator,
    })


def prediction_id(evidence_key, prediction):
    return fingerprint({"evidence_id": evidence_key, "parser_version": PARSER_VERSION, "prediction": prediction})


def label_compatible(label, prediction, manifest_hash):
    required = ("evidence_id", "prediction_id", "document_sha256", "parser_version")
    return all(label.get(key) and label.get(key) == prediction.get(key) for key in required) and label.get("manifest_hash") == manifest_hash
