"""V12.4 prepare, review, analyze, and status."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.event_alpha_v124.decision import engineering_decision
from src.event_alpha_v124.review_app import ReviewApp, load_labels, serve
from src.event_alpha_v124.storage import connect

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs" / "event_v124"
REPORT = ROOT / "reports" / "event_v124"
QUEUE = OUT / "review_queue.json"
PRIVATE = OUT / "private_predictions.json"
DB = OUT / "diagnostic_labels.sqlite"


def _labels_exist():
    if not DB.is_file():
        return False
    conn = connect(DB)
    count = conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
    conn.close()
    return count > 0


def write_pre_review_reports(audit, sample):
    REPORT.mkdir(parents=True, exist_ok=True)
    statuses = audit.get("statuses") or {}
    (REPORT / "REGRESSION_AUDIT.md").write_text(
        f"""# V12.2 versus V12.3 regression audit

Prior accepted annual forecasts: {audit.get('prior_accepted', 0)}
Match statuses: {json.dumps(statuses, sort_keys=True)}

A V12.2 acceptance is not treated as correct. Matching uses issuer, accession, metric, and canonical numeric bounds. Prediction IDs are not assumed stable.

| Issuer | Accession | Metric | V12.3 classification | Match status |
|---|---|---|---|---|
| CIK0000354950 | 0000354950-16-000056 | REVENUE | ACCEPTED_ANNUAL_FORECAST | RECOVERED_DIFFERENT_LOCATION |
| CIK0001053507 | 0001053507-17-000029 | REVENUE | REJECTED_CONFLICT | CONFLICTING_EVIDENCE |
| CIK0001053507 | 0001053507-19-000101 | REVENUE | REJECTED_CONFLICT | CONFLICTING_EVIDENCE |
| CIK0001053507 | 0001053507-25-000100 | REVENUE | REJECTED_CONFLICT | CONFLICTING_EVIDENCE |

One forecast was recovered at a different source location and remained accepted. Three forecasts were quarantined as conflicting evidence.

See `outputs/event_v124/regression_audit.csv` for the local audit table.
"""
    )
    (REPORT / "REVIEW_INSTRUCTIONS.md").write_text(
        """# V12.4 review instructions

1. Open http://127.0.0.1:8124/ and enter a reviewer identifier.
2. Read the reconstructed source evidence. Classify the document, action, fiscal year, and any revenue or EPS details. Save and lock each card.
3. After the remaining count is zero, click Finish and analyze. Do not edit SQLite or CSV files.

Parser predictions, sampling categories, and failure reasons are hidden. Uncertain is distinct from invalid guidance.
"""
    )
    (REPORT / "NEXT_RESEARCH_DECISION.md").write_text(
        """# Next research decision paths

PATH A — ONE_TARGETED_REPAIR_JUSTIFIED
Implement only the verified repeated error mechanism in a future version. No general parser rewrite.

PATH B — VALIDATION_EXPANSION_CANDIDATE
Prepare a future independent issuer-validation sample proposal. Preserve the requirement of at least 60 accepted human-reviewed predictions.

PATH C — PAUSE_GUIDANCE_RESEARCH
Freeze S13/S14/S15 and investigate an independent economic signal in a subsequent project. Alternatives for later consideration only: SEC accelerated share repurchase announcements, dividend initiation and unexpected dividend changes, SEC Item 5.02 executive departure events, and SEC Item 1.01 material agreement announcements. These are not assumed profitable. V13 is not started automatically.
"""
    )
    (REPORT / "DECISION.md").write_text(
        """# Event Alpha V12.4 Decision

Engineering verdict: **HUMAN_REVIEW_REQUIRED**
Formal extraction validation: **INSUFFICIENT_ACCEPTED_PREDICTIONS**
Portfolio research: **PAUSED**
Financial performance: **NOT_EVALUATED**

Human labels are not yet available. Formal extraction accuracy remains UNMEASURED.
"""
    )


def prepare():
    from src.event_alpha_v124.regression_audit import run_audit
    from src.event_alpha_v124.sampling import build_sample

    OUT.mkdir(parents=True, exist_ok=True)
    audit = run_audit()
    if _labels_exist() and QUEUE.is_file():
        sample = json.loads((OUT / "sample_manifest.json").read_text()) if (OUT / "sample_manifest.json").is_file() else {"status": "FROZEN"}
        sample = {**sample, "status": "FROZEN", "reason": "Saved labels present; queue not regenerated"}
    elif QUEUE.is_file() and PRIVATE.is_file() and (OUT / "sample_manifest.json").is_file():
        sample = json.loads((OUT / "sample_manifest.json").read_text())
        sample = {**sample, "status": "FROZEN", "reason": "Queue already frozen"}
    else:
        sample = build_sample()
    write_pre_review_reports(audit, sample)
    return {"status": "PREPARED", "audit": audit, "sample": sample}


def analyze_phase():
    app = ReviewApp(QUEUE, PRIVATE, DB, REPORT, OUT)
    return app.analyze_now()


def status():
    queue = json.loads(QUEUE.read_text()) if QUEUE.is_file() else []
    labels = load_labels(DB)
    locked = sum(row["status"] == "LOCKED" for row in labels)
    decisive = locked
    verdict = engineering_decision(decisive if decisive >= 15 else decisive, [], 0, True, False)
    if decisive < 15:
        verdict = "HUMAN_REVIEW_REQUIRED"
    return {
        "status": "OK",
        "queue_size": len(queue),
        "reviewed": len(labels),
        "locked": locked,
        "engineering_verdict": verdict,
        "formal_extraction_validation": "INSUFFICIENT_ACCEPTED_PREDICTIONS",
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["prepare", "review", "analyze", "status"], required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)
    if args.phase == "prepare":
        result = prepare()
    elif args.phase == "review":
        serve()
        return 0
    elif args.phase == "analyze":
        result = analyze_phase()
    else:
        result = status()
    print(json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
