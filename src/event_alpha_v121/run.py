"""V12.1 extraction preparation, scoring, and local review."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pandas as pd

from src.event_alpha_v121.audit import write_reports
from src.event_alpha_v121.guidance_history import build_history
from src.event_alpha_v121.fiscal_periods import filing_fiscal_evidence
from src.event_alpha_v121.guidance_parser import parse_guidance_html
from src.event_alpha_v121.provenance import PARSER_VERSION, file_hash, issuer_split
from src.event_alpha_v121.review_app import serve
from src.event_alpha_v121.validation import score_validation

ROOT = Path(__file__).resolve().parents[2]
V12_OUT = ROOT / "outputs" / "event_v12"
OUT = ROOT / "outputs" / "event_v121"
CACHE = V12_OUT / "sec_cache"


def _exhibit_path(accession: str) -> Path | None:
    folder = CACHE / str(accession).replace("-", "")
    if not folder.is_dir():
        return None
    files = [path for path in folder.iterdir() if path.name not in {"index.htm", "meta.json"}]
    return files[0] if len(files) == 1 else None


def prepare() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    manifest_path = V12_OUT / "document_manifest.parquet"
    if not manifest_path.is_file():
        return {"status": "DATA_BLOCKED", "reason": "MANIFEST_MISSING"}
    manifest = pd.read_parquet(manifest_path)
    split = issuer_split(str(int(cik)).zfill(10) for cik in manifest["cik"])
    records = []
    missing = 0
    hash_fail = 0
    parsed_documents = 0
    zero_docs = []
    prior_fiscal: dict[str, list] = {}
    verified = manifest.loc[manifest["status"].eq("VERIFIED_EX99_1")].sort_values(["acceptance_utc", "accession_number"])
    for row in verified.itertuples(index=False):
        path = _exhibit_path(row.accession_number)
        if path is None:
            missing += 1
            continue
        digest = file_hash(path)
        if digest != str(row.source_hash):
            hash_fail += 1
            continue
        cik = str(int(row.cik)).zfill(10)
        raw = path.read_bytes()
        meta = {
            "issuer_id": row.issuer_id,
            "ticker": row.ticker,
            "cik": cik,
            "accession_number": row.accession_number,
            "acceptance_timestamp": str(row.acceptance_utc),
            "known_at": str(row.acceptance_utc),
            "document_sha256": digest,
            "source_hash": digest,
            "prior_fiscal_evidence": list(prior_fiscal.get(cik, [])),
        }
        parsed = parse_guidance_html(raw, meta)
        parsed_documents += 1
        document_text = raw.decode("utf-8", errors="replace")
        plain = re.sub(r"<[^>]+>", " ", document_text)
        prior_fiscal.setdefault(cik, []).extend(filing_fiscal_evidence(plain))
        if not parsed:
            zero_docs.append(
                {
                    "evidence_id": digest,
                    "issuer_id": row.issuer_id,
                    "ticker": row.ticker,
                    "cik": cik,
                    "accession_number": row.accession_number,
                    "acceptance_timestamp": str(row.acceptance_utc),
                    "partition": split[cik],
                    "queue_kind": "ZERO_DETECTION",
                    "source_excerpt": "No guidance candidate was extracted. Review the exhibit for missed guidance.",
                    "sec_link": f"https://www.sec.gov/Archives/edgar/data/{int(row.cik)}/{str(row.accession_number).replace('-', '')}/{path.name}",
                }
            )
        for item in parsed:
            item["partition"] = split[cik]
            item["sec_link"] = f"https://www.sec.gov/Archives/edgar/data/{int(row.cik)}/{str(row.accession_number).replace('-', '')}/{path.name}"
            records.append(item)
    if missing and not records:
        return {"status": "DATA_BLOCKED", "missing": missing}
    predictions = pd.DataFrame(records)
    if not predictions.empty:
        predictions.to_parquet(OUT / "predictions.parquet", index=False)
    else:
        pd.DataFrame().to_parquet(OUT / "predictions.parquet", index=False)
    history = build_history(records)
    pd.DataFrame(history["revisions"]).to_csv(OUT / "revision_history.csv", index=False)

    accepted_validation = [
        row for row in records
        if row.get("partition") == "validation" and row.get("confidence_class") == "HIGH_CONFIDENCE"
    ]
    rejected = [row for row in records if row.get("confidence_class") != "HIGH_CONFIDENCE"]
    rejected = sorted(rejected, key=lambda row: row["prediction_id"])
    diagnostic = rejected[:: max(1, len(rejected) // 30)][:30] if rejected else []
    queue = []
    for row in accepted_validation + diagnostic:
        queue.append(
            {
                "evidence_id": row["evidence_id"],
                "prediction_id": row["prediction_id"],
                "issuer_id": row.get("issuer_id"),
                "ticker": row.get("ticker"),
                "accession_number": row.get("accession_number"),
                "acceptance_timestamp": row.get("acceptance_timestamp"),
                "partition": row.get("partition"),
                "queue_kind": "ACCEPTED_VALIDATION" if row in accepted_validation else "DIAGNOSTIC_REJECTED",
                "source_excerpt": row.get("source_excerpt"),
                "neighbor_rows": row.get("neighbor_rows", ""),
                "column_heading": row.get("column_heading", ""),
                "row_label": row.get("row_label", ""),
                "table_caption": row.get("table_caption", ""),
                "sec_link": row.get("sec_link"),
                "prediction": {
                    key: row.get(key)
                    for key in ("metric", "accounting_basis", "period_type", "fiscal_year", "period_end", "guidance_low", "guidance_high", "confidence_class")
                },
            }
        )
    # Keep queue order deterministic and do not put predictions into the CSV used for blind review.
    queue_csv = pd.DataFrame([{k: v for k, v in item.items() if k != "prediction"} for item in queue])
    queue_csv.to_csv(OUT / "review_queue.csv", index=False)
    (OUT / "review_queue.json").write_text(json.dumps(queue, default=str))
    pd.DataFrame(zero_docs).to_csv(OUT / "document_recall_queue.csv", index=False)
    (OUT / "document_recall_queue.json").write_text(json.dumps(zero_docs, default=str))
    rejected_counts = {}
    for row in history["rejected"]:
        reason = str(row.get("reject_reason") or "UNKNOWN")
        rejected_counts[reason] = rejected_counts.get(reason, 0) + 1
    (OUT / "history_rejects.json").write_text(json.dumps(rejected_counts, indent=2))
    sample = {
        "parser_version": PARSER_VERSION,
        "accepted_validation": len(accepted_validation),
        "diagnostic_rejected": len(diagnostic),
        "zero_detection_documents": len(zero_docs),
        "missing_documents": missing,
        "hash_failures": hash_fail,
        "split": split,
    }
    (OUT / "sample_manifest.json").write_text(json.dumps(sample, indent=2))
    # Touch the label database without writing reviewer identities into reports.
    from src.event_alpha_v121.review_app import connect

    connect().close()
    summary = {
        "status": "PREPARED",
        "candidates": len(records),
        "high_confidence": sum(row.get("confidence_class") == "HIGH_CONFIDENCE" for row in records),
        "ambiguous": sum(row.get("confidence_class") == "AMBIGUOUS" for row in records),
        "accepted_validation": len(accepted_validation),
        "revisions": len(history["revisions"]),
        "missing": missing,
        "hash_failures": hash_fail,
        "parsed_documents": parsed_documents,
        "zero_detection_documents": len(zero_docs),
    }
    (OUT / "prepare_summary.json").write_text(json.dumps(summary, indent=2))
    return summary


def _labels_joined(predictions: pd.DataFrame) -> list[dict]:
    from src.event_alpha_v121.review_app import connect, DB_PATH

    if predictions.empty or not DB_PATH.is_file():
        return predictions.to_dict(orient="records") if not predictions.empty else []
    conn = connect()
    labels = pd.read_sql_query("SELECT evidence_id, reviewer, payload, locked FROM labels", conn)
    conn.close()
    rows = []
    by_id = {row["evidence_id"]: row for row in labels.to_dict(orient="records")}
    for pred in predictions.to_dict(orient="records"):
        item = dict(pred)
        label = by_id.get(pred.get("evidence_id"))
        if label:
            payload = json.loads(label["payload"])
            item["human_reviewer"] = label["reviewer"]
            item["review_locked"] = bool(label["locked"])
            for key, value in payload.items():
                if key.startswith("human_"):
                    item[key] = value
        rows.append(item)
    return rows


def score() -> dict:
    pred_path = OUT / "predictions.parquet"
    if not pred_path.is_file():
        return {"status": "DATA_BLOCKED", "reason": "PREDICTIONS_MISSING"}
    predictions = pd.read_parquet(pred_path)
    if not predictions.empty and "parser_version" in predictions.columns:
        versions = set(predictions["parser_version"].astype(str))
        if versions != {PARSER_VERSION}:
            return {"status": "DATA_BLOCKED", "reason": "STALE_PARSER_VERSION"}
    manifest = pd.read_parquet(V12_OUT / "document_manifest.parquet")
    if not predictions.empty and "document_sha256" in predictions.columns:
        hashes = dict(zip(manifest["accession_number"].astype(str), manifest["source_hash"].astype(str)))
        for accession, digest in zip(predictions["accession_number"].astype(str), predictions["document_sha256"].astype(str)):
            if hashes.get(accession) and hashes.get(accession) != digest:
                return {"status": "DATA_BLOCKED", "reason": "SOURCE_HASH_MISMATCH"}
    history_path = OUT / "revision_history.csv"
    revisions = []
    if history_path.is_file() and history_path.stat().st_size > 1:
        try:
            revisions = pd.read_csv(history_path).to_dict(orient="records")
        except pd.errors.EmptyDataError:
            revisions = []
    rejects = {}
    reject_path = OUT / "history_rejects.json"
    if reject_path.is_file():
        rejects = json.loads(reject_path.read_text())
    rows = _labels_joined(predictions)
    required = []
    if not predictions.empty:
        required = predictions.loc[
            predictions["partition"].eq("validation") & predictions["confidence_class"].eq("HIGH_CONFIDENCE"),
            "prediction_id",
        ].astype(str).tolist()
    result = score_validation(rows, required)
    result["accepted_required"] = len(set(required))
    zero_docs = 0
    zero_path = OUT / "document_recall_queue.csv"
    if zero_path.is_file():
        zero_docs = len(pd.read_csv(zero_path))
    queue_n = len(pd.read_csv(OUT / "review_queue.csv")) if (OUT / "review_queue.csv").is_file() else 0
    rejected = [{"reject_reason": reason} for reason, count in rejects.items() for _ in range(int(count))]
    parsed_documents = 0
    summary_path = OUT / "prepare_summary.json"
    if summary_path.is_file():
        parsed_documents = int(json.loads(summary_path.read_text()).get("parsed_documents") or 0)
    status = write_reports(
        predictions,
        {"revisions": revisions, "rejected": rejected},
        manifest,
        result,
        queue_n,
        zero_docs,
        parsed_documents=parsed_documents,
        joined_rows=rows,
    )
    result["verdict"] = status
    (OUT / "score_summary.json").write_text(json.dumps(result, indent=2, default=str))
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["prepare", "score", "review"], required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)
    if args.phase == "review":
        serve()
        return 0
    if args.phase == "prepare":
        result = prepare()
    else:
        result = score()
    print(json.dumps({k: result[k] for k in result if k != "split"}, default=str))
    return 0 if result.get("status") != "DATA_BLOCKED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
