"""V12.2 diagnose, prepare, score, review, and report."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from src.event_alpha_v122.diagnostics import run_diagnostics
from src.event_alpha_v122.fiscal_calendar import load_pit_observations, parse_utc
from src.event_alpha_v122.guidance_history import build_history, deduplicate
from src.event_alpha_v122.guidance_parser import parse_guidance_html
from src.event_alpha_v122.provenance import MANIFEST_HASH, PARSER_VERSION, file_hash, issuer_split
from src.event_alpha_v122.review_app import serve
from src.event_alpha_v122.validation import compatible_rows, decide, expansion_estimate
from src.event_alpha_v121.validation import score_validation

ROOT = Path(__file__).resolve().parents[2]
V12_OUT = ROOT / "outputs" / "event_v12"
OUT = ROOT / "outputs" / "event_v122"
CACHE = V12_OUT / "sec_cache"
REPORT = ROOT / "reports" / "event_v122"


def _exhibit_path(accession: str):
    folder = CACHE / str(accession).replace("-", "")
    if not folder.is_dir():
        return None
    files = [path for path in folder.iterdir() if path.name not in {"index.htm", "meta.json"}]
    return files[0] if len(files) == 1 else None


def prepare() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    manifest_path = V12_OUT / "document_manifest.parquet"
    if not manifest_path.is_file() or file_hash(manifest_path) != MANIFEST_HASH:
        return {"status": "DATA_BLOCKED", "reason": "MANIFEST_MISMATCH"}
    manifest = pd.read_parquet(manifest_path)
    split = issuer_split(str(int(cik)).zfill(10) for cik in manifest["cik"])
    verified = manifest.loc[manifest["status"].eq("VERIFIED_EX99_1")].sort_values(["acceptance_utc", "accession_number"])
    records = []
    counts = {"numeric_cells_scanned": 0, "prospective_table_regions": 0, "parsed_documents": 0, "missing": 0, "hash_failures": 0}
    zero_docs = []
    pit_cache = {}
    for row in verified.itertuples(index=False):
        path = _exhibit_path(row.accession_number)
        if path is None:
            counts["missing"] += 1
            continue
        digest = file_hash(path)
        if digest != str(row.source_hash):
            counts["hash_failures"] += 1
            continue
        cik = str(int(row.cik)).zfill(10)
        if row.ticker not in pit_cache:
            pit_cache[row.ticker] = load_pit_observations(str(row.ticker), str(row.issuer_id))
        acceptance = parse_utc(row.acceptance_utc)
        observations = [item for item in pit_cache[row.ticker] if acceptance is not None and item.known_at < acceptance]
        meta = {
            "issuer_id": row.issuer_id,
            "ticker": row.ticker,
            "cik": cik,
            "accession_number": row.accession_number,
            "acceptance_timestamp": str(row.acceptance_utc),
            "document_sha256": digest,
            "fiscal_observations": observations,
        }
        parsed, local = parse_guidance_html(path.read_bytes(), meta)
        counts["parsed_documents"] += 1
        counts["numeric_cells_scanned"] += local.get("numeric_cells_scanned", 0)
        counts["prospective_table_regions"] += local.get("prospective_table_regions", 0)
        if not parsed:
            zero_docs.append({
                "evidence_id": digest,
                "issuer_id": row.issuer_id,
                "ticker": row.ticker,
                "accession_number": row.accession_number,
                "acceptance_timestamp": str(row.acceptance_utc),
                "partition": split[cik],
                "queue_kind": "RECALL",
                "source_excerpt": "No admitted guidance candidate. Review the exhibit for missed guidance.",
                "sec_link": f"https://www.sec.gov/Archives/edgar/data/{int(row.cik)}/{str(row.accession_number).replace('-', '')}/{path.name}",
            })
        for item in parsed:
            item["partition"] = split[cik]
            item["manifest_hash"] = MANIFEST_HASH
            item["sec_link"] = f"https://www.sec.gov/Archives/edgar/data/{int(row.cik)}/{str(row.accession_number).replace('-', '')}/{path.name}"
            records.append(item)
    if counts["missing"] and not records and counts["parsed_documents"] == 0:
        return {"status": "DATA_BLOCKED", "missing": counts["missing"]}
    kept, rejected = deduplicate(records)
    # Preserve terminal classifications for duplicates and conflicts.
    final = kept + rejected
    history = build_history(kept)
    frame = pd.DataFrame(final)
    frame.to_parquet(OUT / "predictions.parquet", index=False)
    pd.DataFrame(history["revisions"]).to_csv(OUT / "revision_history.csv", index=False)
    accepted = [row for row in kept if row.get("partition") == "validation" and row.get("classification") == "ACCEPTED_ANNUAL_FORECAST"]
    queue = []
    for row in accepted:
        queue.append({
            "evidence_id": row["evidence_id"],
            "prediction_id": row["prediction_id"],
            "document_sha256": row["document_sha256"],
            "parser_version": PARSER_VERSION,
            "manifest_hash": MANIFEST_HASH,
            "issuer_id": row.get("issuer_id"),
            "ticker": row.get("ticker"),
            "accession_number": row.get("accession_number"),
            "acceptance_timestamp": row.get("acceptance_timestamp"),
            "partition": "validation",
            "queue_kind": "ACCEPTED_VALIDATION",
            "source_excerpt": row.get("source_excerpt"),
            "sec_link": row.get("sec_link"),
            "prediction": {key: row.get(key) for key in ("metric", "classification", "guidance_low", "guidance_high", "period_end")},
        })
    pd.DataFrame([{k: v for k, v in item.items() if k != "prediction"} for item in queue]).to_csv(OUT / "review_queue.csv", index=False)
    (OUT / "review_queue.json").write_text(json.dumps(queue, default=str))
    pd.DataFrame(zero_docs).to_csv(OUT / "document_recall_queue.csv", index=False)
    (OUT / "document_recall_queue.json").write_text(json.dumps(zero_docs, default=str))
    summary = {
        "status": "PREPARED",
        "parser_version": PARSER_VERSION,
        "candidates": len(final),
        "accepted_annual": sum(row.get("classification") == "ACCEPTED_ANNUAL_FORECAST" for row in kept),
        "accepted_quarterly": sum(row.get("classification") == "ACCEPTED_QUARTERLY_FORECAST" for row in kept),
        "accepted_validation": len(accepted),
        "classifications": pd.Series([row.get("classification") for row in final]).value_counts().to_dict() if final else {},
        "events": history["events"],
        "revisions": len(history["revisions"]),
        **counts,
        "zero_detection_documents": len(zero_docs),
    }
    (OUT / "prepare_summary.json").write_text(json.dumps(summary, indent=2, default=str))
    (OUT / "sample_manifest.json").write_text(json.dumps({"parser_version": PARSER_VERSION, "manifest_hash": MANIFEST_HASH, "accepted_validation": len(accepted)}, indent=2))
    return summary


def score() -> dict:
    path = OUT / "predictions.parquet"
    if not path.is_file():
        return {"status": "DATA_BLOCKED", "reason": "PREDICTIONS_MISSING"}
    predictions = pd.read_parquet(path)
    rows = predictions.to_dict(orient="records") if not predictions.empty else []
    labels = []
    db = OUT / "review_labels.sqlite"
    if db.is_file():
        import sqlite3
        conn = sqlite3.connect(db)
        try:
            raw = pd.read_sql_query("SELECT evidence_id, reviewer, payload, locked FROM labels", conn)
        except Exception:
            raw = pd.DataFrame()
        conn.close()
        for item in raw.to_dict(orient="records"):
            payload = json.loads(item["payload"])
            labels.append({**payload, "human_reviewer": item["reviewer"], "review_locked": bool(item["locked"])})
    compatible, incompatible = compatible_rows(labels, rows)
    required = [row["prediction_id"] for row in rows if row.get("partition") == "validation" and row.get("classification") == "ACCEPTED_ANNUAL_FORECAST"]
    scored = score_validation(compatible, required) if compatible else score_validation([], required)
    verdict = decide(True, len(set(required)), scored.get("reviewed") or 0, scored.get("status"))
    result = {**scored, "verdict": verdict, "accepted_validation": len(set(required)), "incompatible_labels": len(incompatible), "status": verdict}
    (OUT / "score_summary.json").write_text(json.dumps(result, indent=2, default=str))
    return result


def report() -> dict:
    summary = json.loads((OUT / "prepare_summary.json").read_text())
    scored = json.loads((OUT / "score_summary.json").read_text()) if (OUT / "score_summary.json").is_file() else {}
    predictions = pd.read_parquet(OUT / "predictions.parquet")
    verified = 86
    accepted = int(summary.get("accepted_annual") or 0)
    manifest = pd.read_parquet(V12_OUT / "document_manifest.parquet")
    split = issuer_split(str(int(cik)).zfill(10) for cik in manifest["cik"])
    validation_verified = int(sum(1 for row in manifest.loc[manifest["status"].eq("VERIFIED_EX99_1")].itertuples(index=False) if split[str(int(row.cik)).zfill(10)] == "validation"))
    expansion = expansion_estimate(int(summary.get("accepted_validation") or 0), validation_verified)
    classes = summary.get("classifications") or {}
    reasons = predictions["ambiguity_reason"].fillna("") if not predictions.empty else pd.Series(dtype=str)
    fiscal = predictions["endpoint_source"].fillna("NONE") if not predictions.empty and "endpoint_source" in predictions else pd.Series(dtype=str)
    events = summary.get("events") or {}
    rows = [
        ("Attempted documents", 120, 120, 120),
        ("Verified exhibits", 86, 86, int(summary.get("parsed_documents") or 0)),
        ("Numeric cells inspected", "UNMEASURED", "UNMEASURED", int(summary.get("numeric_cells_scanned") or 0)),
        ("Prospective guidance regions", "UNMEASURED", "UNMEASURED", int(summary.get("prospective_table_regions") or 0)),
        ("Guidance candidates", 281, 12272, int(summary.get("candidates") or 0)),
        ("Candidates per exhibit", round(281 / 86, 2), round(12272 / 86, 2), round((summary.get("candidates") or 0) / max(1, summary.get("parsed_documents") or 1), 2)),
        ("High-confidence forecasts", 23, 5, int(predictions["classification"].isin(["ACCEPTED_ANNUAL_FORECAST", "ACCEPTED_QUARTERLY_FORECAST"]).sum()) if not predictions.empty else 0),
        ("Accepted annual forecasts", "UNMEASURED", 0, accepted),
        ("Accepted quarterly forecasts", "UNMEASURED", "UNMEASURED", int(summary.get("accepted_quarterly") or 0)),
        ("Reconciliation-only records", "UNMEASURED", 255, int(classes.get("RECONCILIATION_ONLY") or 0)),
        ("Ambiguous guidance", 258, 12012, int(classes.get("AMBIGUOUS_GUIDANCE") or 0)),
        ("Historical records rejected", "UNMEASURED", "UNMEASURED", int(classes.get("REJECTED_NON_GUIDANCE") or 0)),
        ("Duplicate records rejected", 7, 0, int(classes.get("REJECTED_DUPLICATE") or 0)),
        ("Missing revenue units", 144, 77, int(reasons.str.contains("MISSING_REVENUE_UNIT").sum()) if len(reasons) else 0),
        ("Unresolved fiscal periods", 24, 11967, int(predictions["fiscal_status"].fillna("").ne("RESOLVED").sum()) if not predictions.empty else 0),
        ("Explicit fiscal endpoints", "UNMEASURED", "UNMEASURED", int(fiscal.isin(["LOCAL_EXPLICIT", "HEADING_EXPLICIT", "SAME_FILING"]).sum()) if len(fiscal) else 0),
        ("Inferred fiscal endpoints", "UNMEASURED", "UNMEASURED", int(fiscal.eq("INFERRED_FIXED_CALENDAR").sum()) if len(fiscal) else 0),
        ("Annual revenue forecasts", "UNMEASURED", 48, int(((predictions.classification == "ACCEPTED_ANNUAL_FORECAST") & (predictions.metric == "REVENUE")).sum()) if not predictions.empty else 0),
        ("Annual diluted EPS forecasts", "UNMEASURED", 19, int(((predictions.classification == "ACCEPTED_ANNUAL_FORECAST") & (predictions.metric == "EPS")).sum()) if not predictions.empty else 0),
        ("Comparable annual revisions", 1, 0, int(summary.get("revisions") or 0)),
        ("S13 upward revisions", "UNMEASURED", 0, int(events.get("raises_revenue") or 0)),
        ("S14 upward revisions", "UNMEASURED", 0, int(events.get("raises_eps") or 0)),
        ("S15 joint upward revisions", 0, 0, int(events.get("joint_raises") or 0)),
        ("Distinct issuers", 15, 15, int(predictions["issuer_id"].nunique()) if not predictions.empty else 0),
        ("Accepted validation predictions", "UNMEASURED", 0, int(summary.get("accepted_validation") or 0)),
        ("Independent human reviews", 0, 0, int(scored.get("reviewed") or 0)),
        ("Measured precision", "UNMEASURED", "UNMEASURED", "UNMEASURED"),
        ("Complete-record accuracy", "UNMEASURED", "UNMEASURED", "UNMEASURED"),
        ("Document-level recall", "UNMEASURED", "UNMEASURED", "UNMEASURED"),
        ("Additional estimated documents required", "UNMEASURED", "UNMEASURED", expansion.get("estimated_documents") if expansion.get("estimated_documents") is not None else "UNMEASURED"),
    ]
    REPORT.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=["Metric", "V12", "V12.1", "V12.2"]).to_csv(REPORT / "EXTRACTION_COMPARISON.csv", index=False)
    verdict = scored.get("verdict") or "INSUFFICIENT_ACCEPTED_PREDICTIONS"
    (REPORT / "ROOT_CAUSE_AUDIT.md").write_text(
        """# V12.2 root-cause audit

The V12.1 candidate explosion was an admission failure, not a recall gain.

- 11,200 of 12,272 candidates, 91.26%, came from table cells.
- Median stored excerpt length was 5 characters, consistent with isolated numeric cells.
- 12,132 candidates lacked a numeric range.
- 11,782 candidates had no inferred forward-looking evidence in the stored excerpt or headings.
- 10,244 candidates had guidance role UNRESOLVED.
- 255 records were RECONCILIATION_ONLY and were omitted from the high-confidence and ambiguous totals.
- 37 documents produced more than 100 candidates each. The largest document produced 830.

These diagnostics are inferred from stored V12.1 fields. They are not independently verified extraction errors.

V12.2 admits a candidate only from a prospective region and takes numeric values only from the local cell or sentence.
"""
    )
    (REPORT / "FISCAL_CALENDAR_AUDIT.md").write_text(
        f"""# V12.2 fiscal-calendar audit

Explicit endpoints: {int(fiscal.isin(['LOCAL_EXPLICIT', 'HEADING_EXPLICIT', 'SAME_FILING']).sum()) if len(fiscal) else 0}
Inferred fixed-calendar endpoints: {int(fiscal.eq('INFERRED_FIXED_CALENDAR').sum()) if len(fiscal) else 0}
Unresolved or date-unresolved records: {int(predictions['fiscal_status'].fillna('').ne('RESOLVED').sum()) if not predictions.empty else 0}

A single historical month and day is not used. Variable 52/53-week calendars are not inferred as fixed dates. Future filings are excluded by requiring evidence known strictly before acceptance.
"""
    )
    (REPORT / "VALIDATION_READINESS.md").write_text(
        f"""# V12.2 validation readiness

Accepted validation predictions: {summary.get('accepted_validation')}
Independent reviews: {scored.get('reviewed', 0)}
Required accepted validation reviews: 60
Expansion estimate status: {expansion.get('status')}
Estimated additional documents: {expansion.get('estimated_documents')}

The estimate is unidentified when the accepted validation rate is zero. No additional SEC documents were downloaded.

Future validation-only sampling, if later authorized, should use previously unseen issuers, official 8-K Item 2.02 Exhibit 99.1 filings, multiple sectors, multiple fiscal-calendar types, and multiple years. Selection must not use future returns or easy-example cherry-picking.

Held-out V12.1 issuers are previously observed validation data. A new independent sample is required before external-validity claims.

Rejected candidates are not a substitute labeling population.
"""
    )
    (REPORT / "DECISION.md").write_text(
        f"""# Event Alpha V12.2 Decision

Verdict: **{verdict}**

Accepted annual forecasts: {accepted}
Accepted validation predictions: {summary.get('accepted_validation')}
Preliminary S13 upward revisions: {events.get('raises_revenue', 0)}
Preliminary S14 upward revisions: {events.get('raises_eps', 0)}
Preliminary S15 joint upward revisions: {events.get('joint_raises', 0)}

Precision, complete-record accuracy, and document-level recall remain UNMEASURED. No returns, event studies, or portfolio simulations were run. Nothing was pushed, merged, or deployed.
"""
    )
    return {"status": "REPORTED", "verdict": verdict, "expansion": expansion}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["diagnose", "prepare", "score", "review", "report"], required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)
    if args.phase == "diagnose":
        result = run_diagnostics()
    elif args.phase == "prepare":
        result = prepare()
    elif args.phase == "score":
        result = score()
    elif args.phase == "report":
        result = report()
    else:
        summary_path = OUT / "prepare_summary.json"
        accepted = 0
        if summary_path.is_file():
            accepted = int(json.loads(summary_path.read_text()).get("accepted_validation") or 0)
        if accepted == 0:
            result = {"status": "REVIEW_NOT_APPLICABLE", "reason": "NO_ACCEPTED_VALIDATION_PREDICTIONS"}
        else:
            serve()
            return 0
    print(json.dumps({k: result[k] for k in result if k not in {"development", "classifications", "events"}}, default=str))
    return 0 if result.get("status") not in {"DATA_BLOCKED"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
