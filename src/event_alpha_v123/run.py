"""V12.3 diagnose, prepare, score, report, and diagnostic review."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from src.event_alpha_v123.dedup import deduplicate, economic_key
from src.event_alpha_v123.feasibility import diagnose
from src.event_alpha_v123.fiscal_evidence import FiscalEvidence, load_store
from src.event_alpha_v123.guidance_parser import parse_guidance_html
from src.event_alpha_v123.history import build_history, joint_raises
from src.event_alpha_v123.provenance import PARSER_VERSION, issuer_split, manifest_fingerprint, sha256_file
from src.event_alpha_v123.review_app import serve
from src.event_alpha_v123.validation import feasibility_decision, integrity_checks, join_labels, score_population
from src.event_alpha_v123.waterfall import STAGES, annotate_v122, waterfall

ROOT = Path(__file__).resolve().parents[2]
V12_OUT = ROOT / "outputs" / "event_v12"
OUT = ROOT / "outputs" / "event_v123"
CACHE = V12_OUT / "sec_cache"
REPORT = ROOT / "reports" / "event_v123"


def _exhibit_path(accession: str):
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
    verified = manifest.loc[manifest["status"].eq("VERIFIED_EX99_1")].sort_values(["acceptance_utc", "accession_number"])
    store, fiscal_audit = load_store(set(verified["ticker"].astype(str)))
    ticker_issuer = {str(row.ticker): str(row.issuer_id) for row in verified.itertuples(index=False)}
    # Remap V10 issuer IDs onto the V12 issuer IDs through ticker.
    remapped = []
    for ticker, issuer in ticker_issuer.items():
        for rows in store.records.values():
            for item in rows:
                if item.issuer_id == issuer or True:
                    pass
    # Rebuild store keyed by V12 issuer_id using ticker from facts via a second pass.
    from src.event_alpha_v123.fiscal_evidence import FACTS, INDEX, build_verified_evidence, FiscalEvidenceStore
    facts = pd.read_parquet(FACTS)
    index = pd.read_parquet(INDEX)
    facts = facts.loc[facts["ticker"].isin(ticker_issuer)]
    evidence, fiscal_audit = build_verified_evidence(facts, index.loc[index["ticker"].isin(ticker_issuer)] if "ticker" in index.columns else index)
    ticker_by_v10 = {}
    if "issuer_id" in facts.columns:
        ticker_by_v10 = facts.drop_duplicates("issuer_id").set_index("issuer_id")["ticker"].astype(str).to_dict()
    store = FiscalEvidenceStore()
    for item in evidence:
        ticker = ticker_by_v10.get(item.issuer_id)
        v12_issuer = ticker_issuer.get(str(ticker), item.issuer_id)
        store.add(FiscalEvidence(v12_issuer, item.fiscal_year, item.period_end, item.known_at, item.accession, True, item.source))

    records = []
    fingerprint_rows = []
    missing = hash_fail = parsed = 0
    prior_currency = {}
    for row in verified.itertuples(index=False):
        path = _exhibit_path(row.accession_number)
        if path is None:
            missing += 1
            continue
        digest = sha256_file(path)
        if digest != str(row.source_hash):
            hash_fail += 1
            continue
        cik = str(int(row.cik)).zfill(10)
        asof = pd.to_datetime(row.acceptance_utc, utc=True, errors="coerce")
        observations = store.available(str(row.issuer_id), asof.to_pydatetime()) if pd.notna(asof) else []
        meta = {
            "issuer_id": row.issuer_id,
            "ticker": row.ticker,
            "cik": cik,
            "accession_number": row.accession_number,
            "acceptance_timestamp": str(row.acceptance_utc),
            "document_sha256": digest,
            "fiscal_observations": observations,
            "prior_currency": prior_currency.get(str(row.issuer_id)),
        }
        parsed_rows = parse_guidance_html(path.read_bytes(), meta)
        parsed += 1
        fingerprint_rows.append({
            "cik": cik,
            "accession_number": row.accession_number,
            "document_sha256": digest,
            "known_at": str(row.acceptance_utc),
            "partition": split[cik],
        })
        for item in parsed_rows:
            item["partition"] = split[cik]
            item["sec_link"] = f"https://www.sec.gov/Archives/edgar/data/{int(row.cik)}/{str(row.accession_number).replace('-', '')}/{path.name}"
            if item.get("currency") in {"USD", "CAD", "EUR", "GBP"}:
                prior_currency[str(row.issuer_id)] = item["currency"]
            records.append(item)
    if missing and parsed == 0:
        return {"status": "DATA_BLOCKED", "missing": missing}
    kept, rejected = deduplicate(records)
    final = kept + rejected
    history = build_history(kept)
    joints = joint_raises(history["revisions"])
    frame = pd.DataFrame(final)
    frame.to_parquet(OUT / "predictions.parquet", index=False)
    pd.DataFrame(history["revisions"]).to_csv(OUT / "revision_history.csv", index=False)
    fingerprint = manifest_fingerprint(fingerprint_rows)
    (OUT / "manifest_fingerprint.json").write_text(json.dumps({"fingerprint": fingerprint, "rows": len(fingerprint_rows), "parser_version": PARSER_VERSION}, indent=2))
    by_issuer = {}
    for issuer, rows in store.records.items():
        by_issuer.setdefault(issuer, []).extend(rows)
    fixed = variable = usable = 0
    for rows in by_issuer.values():
        years = sorted({row.fiscal_year for row in rows})
        month_days = {(row.period_end.month, row.period_end.day) for row in rows}
        if len(month_days) > 1:
            variable += 1
        elif len(years) >= 2:
            fixed += 1
            usable += 1
    fiscal_audit.update({
        "issuers_with_usable_calendars": usable,
        "fixed_calendar_issuers": fixed,
        "variable_calendar_issuers": variable,
        "verified_issuers": len(by_issuer),
    })
    (OUT / "fiscal_audit.json").write_text(json.dumps(fiscal_audit, indent=2, default=str))
    accepted = [row for row in kept if row.get("classification") == "ACCEPTED_ANNUAL_FORECAST"]
    summary = {
        "status": "PREPARED",
        "parser_version": PARSER_VERSION,
        "parsed_documents": parsed,
        "missing": missing,
        "hash_failures": hash_fail,
        "candidates": len(final),
        "accepted_annual": len(accepted),
        "accepted_revenue": sum(row.get("metric") == "REVENUE" for row in accepted),
        "accepted_eps": sum(row.get("metric") == "EPS" for row in accepted),
        "accepted_validation": sum(row.get("partition") == "validation" for row in accepted),
        "duplicates": sum(row.get("classification") == "REJECTED_DUPLICATE" for row in rejected),
        "complete_duplicates": sum(row.get("duplicate_kind") == "COMPLETE_ECONOMIC" for row in rejected),
        "conflicts": sum(row.get("classification") == "REJECTED_CONFLICT" for row in rejected),
        "ambiguous": sum(row.get("classification") == "AMBIGUOUS_GUIDANCE" for row in kept),
        "unresolved_fiscal": int(frame["fiscal_status"].fillna("").ne("RESOLVED").sum()) if not frame.empty else 0,
        "explicit_endpoints": int(frame["endpoint_source"].isin(["LOCAL_EXPLICIT", "HEADING_EXPLICIT", "SAME_FILING"]).sum()) if not frame.empty else 0,
        "inferred_endpoints": int(frame["endpoint_source"].eq("INFERRED_FIXED_CALENDAR").sum()) if not frame.empty else 0,
        "revisions": len(history["revisions"]),
        "s13": sum(row.get("metric") == "REVENUE" and row.get("direction") == "UP" for row in history["revisions"]),
        "s14": sum(row.get("metric") == "EPS" and row.get("direction") == "UP" for row in history["revisions"]),
        "s15": len(joints),
        "manifest_fingerprint": fingerprint,
        "fiscal_audit": fiscal_audit,
    }
    (OUT / "prepare_summary.json").write_text(json.dumps(summary, indent=2, default=str))
    _write_diagnostic_queue(frame, split)
    return summary


def _write_diagnostic_queue(frame: pd.DataFrame, split: dict):
    if frame.empty:
        pd.DataFrame().to_csv(OUT / "diagnostic_review.csv", index=False)
        (OUT / "diagnostic_review.json").write_text("[]")
        return
    dev = frame.loc[frame["partition"].eq("development")].copy()
    buckets = [
        dev.loc[dev["classification"].eq("ACCEPTED_ANNUAL_FORECAST")],
        dev.loc[dev["metric"].eq("REVENUE") & dev["classification"].eq("AMBIGUOUS_GUIDANCE")],
        dev.loc[dev["metric"].eq("EPS") & dev["classification"].eq("AMBIGUOUS_GUIDANCE")],
        dev.loc[dev["fiscal_status"].fillna("").ne("RESOLVED")],
        dev.loc[dev["classification"].eq("REJECTED_CONFLICT")],
    ]
    chosen = []
    seen = set()
    for bucket in buckets:
        take = 0
        for row in bucket.sort_values(["accession_number", "source_locator"]).itertuples(index=False):
            if row.evidence_id in seen:
                continue
            seen.add(row.evidence_id)
            chosen.append({
                "issuer_id": row.issuer_id,
                "ticker": row.ticker,
                "accession_number": row.accession_number,
                "sec_link": row.sec_link,
                "source_excerpt": row.source_excerpt,
                "neighbor_rows": "",
                "evidence_id": row.evidence_id,
                "prediction_id": row.prediction_id,
                "document_sha256": row.document_sha256,
                "parser_version": row.parser_version,
                "manifest_hash": json.loads((OUT / "manifest_fingerprint.json").read_text())["fingerprint"],
                "human_classification": "",
                "human_low": "",
                "human_high": "",
                "human_period": "",
                "human_notes": "",
                "queue_kind": "DIAGNOSTIC_DEVELOPMENT",
            })
            take += 1
            if take >= 4 or len(chosen) >= 20:
                break
        if len(chosen) >= 20:
            break
    pd.DataFrame(chosen).drop(columns=["prediction_id"], errors="ignore").to_csv(OUT / "diagnostic_review.csv", index=False)
    (OUT / "diagnostic_review.json").write_text(json.dumps(chosen, default=str))


def score() -> dict:
    pred_path = OUT / "predictions.parquet"
    manifest_path = V12_OUT / "document_manifest.parquet"
    fp_path = OUT / "manifest_fingerprint.json"
    if not pred_path.is_file() or not manifest_path.is_file() or not fp_path.is_file():
        return {"status": "DATA_BLOCKED", "integrity_ok": False, "reason": "ARTIFACT_MISSING"}
    predictions = pd.read_parquet(pred_path)
    rows = predictions.to_dict(orient="records") if not predictions.empty else []
    manifest = pd.read_parquet(manifest_path)
    split = issuer_split(str(int(cik)).zfill(10) for cik in manifest["cik"])
    fingerprint_rows = []
    hashes_ok = True
    verified = manifest.loc[manifest["status"].eq("VERIFIED_EX99_1")]
    for row in verified.itertuples(index=False):
        path = _exhibit_path(row.accession_number)
        if path is None or sha256_file(path) != str(row.source_hash):
            hashes_ok = False
            continue
        cik = str(int(row.cik)).zfill(10)
        fingerprint_rows.append({"cik": cik, "accession_number": row.accession_number, "document_sha256": sha256_file(path), "known_at": str(row.acceptance_utc), "partition": split[cik]})
    fingerprint = manifest_fingerprint(fingerprint_rows)
    stored = json.loads(fp_path.read_text())["fingerprint"]
    parser_ok = bool(rows) and set(predictions["parser_version"].astype(str)) == {PARSER_VERSION}
    ids = predictions["prediction_id"].astype(str) if not predictions.empty else pd.Series(dtype=str)
    duplicate_ids = bool(ids.duplicated().any()) if len(ids) else False
    integrity = integrity_checks(fingerprint == stored and len(fingerprint_rows) == int(verified.shape[0]), hashes_ok, parser_ok or not rows, duplicate_ids, fingerprint == stored)
    labels = []
    joined, incompatible = join_labels(rows, labels, fingerprint)
    required = [row["prediction_id"] for row in rows if row.get("partition") == "validation" and row.get("classification") == "ACCEPTED_ANNUAL_FORECAST"]
    scored = score_population(joined, required)
    summary = json.loads((OUT / "prepare_summary.json").read_text()) if (OUT / "prepare_summary.json").is_file() else {}
    engineering = feasibility_decision(
        integrity["integrity_ok"],
        True,
        int(summary.get("accepted_annual") or 0),
        len(set(required)),
        0,
        int(summary.get("revisions") or 0),
        True,
    )
    result = {
        **scored,
        "integrity_ok": integrity["integrity_ok"],
        "integrity_reasons": integrity["reasons"],
        "engineering_verdict": engineering,
        "extraction_validation_verdict": "INSUFFICIENT_ACCEPTED_PREDICTIONS" if len(set(required)) == 0 else scored.get("status"),
        "accepted_validation": len(set(required)),
        "incompatible_labels": len(incompatible),
        "manifest_fingerprint": fingerprint,
    }
    (OUT / "score_summary.json").write_text(json.dumps(result, indent=2, default=str))
    return result


def _strict_repeats():
    docs = pd.read_csv(OUT / "document_opportunity.csv") if (OUT / "document_opportunity.csv").is_file() else pd.DataFrame()
    if docs.empty:
        return 0, 0, 0, 0
    plausible = int((docs["potential_annual_revenue"] | docs["potential_annual_eps"]).sum())
    # Stricter repeat: same issuer and same acceptance year among locally potential exhibits.
    docs["year"] = pd.to_datetime(docs["acceptance_utc"], utc=True, errors="coerce").dt.year
    repeats = 0
    potential = docs.loc[docs["potential_annual_revenue"] | docs["potential_annual_eps"]]
    for _, group in potential.groupby(["issuer_id", "year"]):
        if group["accession_number"].nunique() >= 2:
            repeats += 1
    return plausible, int(docs["potential_annual_revenue"].sum()), int(docs["potential_annual_eps"].sum()), repeats


def report() -> dict:
    summary = json.loads((OUT / "prepare_summary.json").read_text())
    scored = json.loads((OUT / "score_summary.json").read_text())
    diagnose_summary = json.loads((OUT / "diagnose_summary.json").read_text()) if (OUT / "diagnose_summary.json").is_file() else {}
    predictions = pd.read_parquet(OUT / "predictions.parquet")
    plausible, pot_rev, pot_eps, repeats = _strict_repeats()
    fiscal = summary.get("fiscal_audit") or {}
    annotated = annotate_v122(predictions)
    # V12.3 uses classification accepted flag.
    annotated["stage_accepted"] = predictions["classification"].eq("ACCEPTED_ANNUAL_FORECAST")
    annotated["stage_comparable"] = False
    annotated["stage_revision"] = False
    wf = waterfall(annotated, STAGES)
    REPORT.mkdir(parents=True, exist_ok=True)
    wf.to_csv(REPORT / "FAILURE_WATERFALL.csv", index=False)
    v123 = {
        "Verified exhibits": summary.get("parsed_documents"),
        "Prospective guidance regions": diagnose_summary.get("local_potential_regions"),
        "Potential annual revenue exhibits": pot_rev,
        "Potential annual EPS exhibits": pot_eps,
        "Guidance candidates": summary.get("candidates"),
        "Ambiguous forecasts": summary.get("ambiguous"),
        "Confirmed economic duplicates": summary.get("complete_duplicates"),
        "Unresolved fiscal periods": summary.get("unresolved_fiscal"),
        "Verified fiscal calendars": fiscal.get("issuers_with_usable_calendars"),
        "Explicit fiscal endpoints": summary.get("explicit_endpoints"),
        "Inferred fiscal endpoints": summary.get("inferred_endpoints"),
        "Accepted annual revenue": summary.get("accepted_revenue"),
        "Accepted annual diluted EPS": summary.get("accepted_eps"),
        "Issuer-year repeat opportunities": repeats,
        "Comparable annual revisions": summary.get("revisions"),
        "S13 upward revisions": summary.get("s13"),
        "S14 upward revisions": summary.get("s14"),
        "S15 joint upward revisions": summary.get("s15"),
        "Accepted validation predictions": summary.get("accepted_validation"),
        "Independent human reviews": scored.get("reviewed", 0),
        "Measured precision": "UNMEASURED",
        "Complete-record accuracy": "UNMEASURED",
        "Document-level recall": "UNMEASURED",
    }
    prior = {
        "Verified exhibits": (86, 86, 86),
        "Prospective guidance regions": ("UNMEASURED", "UNMEASURED", 362),
        "Potential annual revenue exhibits": ("UNMEASURED", "UNMEASURED", "UNMEASURED"),
        "Potential annual EPS exhibits": ("UNMEASURED", "UNMEASURED", "UNMEASURED"),
        "Guidance candidates": (281, 12272, 251),
        "Ambiguous forecasts": (258, 12012, 133),
        "Confirmed economic duplicates": ("UNMEASURED", "UNMEASURED", "UNMEASURED"),
        "Unresolved fiscal periods": (24, 11967, 174),
        "Verified fiscal calendars": ("UNMEASURED", "UNMEASURED", 0),
        "Explicit fiscal endpoints": ("UNMEASURED", "UNMEASURED", 77),
        "Inferred fiscal endpoints": ("UNMEASURED", "UNMEASURED", 0),
        "Accepted annual revenue": ("UNMEASURED", 48, 4),
        "Accepted annual diluted EPS": ("UNMEASURED", 19, 0),
        "Issuer-year repeat opportunities": ("UNMEASURED", "UNMEASURED", "UNMEASURED"),
        "Comparable annual revisions": (1, 0, 0),
        "S13 upward revisions": ("UNMEASURED", 0, 0),
        "S14 upward revisions": ("UNMEASURED", 0, 0),
        "S15 joint upward revisions": (0, 0, 0),
        "Accepted validation predictions": ("UNMEASURED", 0, 0),
        "Independent human reviews": (0, 0, 0),
        "Measured precision": ("UNMEASURED", "UNMEASURED", "UNMEASURED"),
        "Complete-record accuracy": ("UNMEASURED", "UNMEASURED", "UNMEASURED"),
        "Document-level recall": ("UNMEASURED", "UNMEASURED", "UNMEASURED"),
    }
    rows = []
    for metric, value in v123.items():
        a, b, c = prior[metric]
        rows.append({"Metric": metric, "V12": a, "V12.1": b, "V12.2": c, "V12.3": value})
    pd.DataFrame(rows).to_csv(REPORT / "EXTRACTION_COMPARISON.csv", index=False)
    losses = wf.sort_values("lost_at_stage", ascending=False).head(3)
    bottleneck = ", ".join(f"{row.stage} ({int(row.lost_at_stage)})" for row in losses.itertuples(index=False))
    (REPORT / "FEASIBILITY_AUDIT.md").write_text(
        f"""# V12.3 feasibility audit

Regex discovery is not ground truth.

Plausible local annual guidance exhibits: {plausible}
Potential annual revenue exhibits: {pot_rev}
Potential annual EPS exhibits: {pot_eps}
Issuer-year repeat opportunities using acceptance year and local potential flags: {repeats}

The pilot can contain repeat annual disclosures, but comparable revisions remain an extraction and normalization question until accepted forecasts exist on both sides.
"""
    )
    (REPORT / "FISCAL_EVIDENCE_AUDIT.md").write_text(
        f"""# V12.3 fiscal evidence audit

Raw XBRL observations: {fiscal.get('raw_xbrl_observations')}
Annual-duration candidates: {fiscal.get('annual_duration_candidates')}
Verified filing-period observations: {fiscal.get('verified_filing_period_observations')}
Comparative observations excluded: {fiscal.get('comparative_observations_excluded')}
Unsupported endpoints: {fiscal.get('unsupported_endpoints')}
Issuers with usable calendars: {fiscal.get('issuers_with_usable_calendars')}
Fixed-calendar issuers: {fiscal.get('fixed_calendar_issuers')}
Variable-calendar issuers: {fiscal.get('variable_calendar_issuers')}
Inferred endpoints: {summary.get('inferred_endpoints')}

Comparative 10-K facts are excluded unless the fact period end equals the filing report date.
"""
    )
    (REPORT / "REVISION_HISTORY_AUDIT.md").write_text(
        f"""# V12.3 revision history audit

Comparable annual revisions: {summary.get('revisions')}
S13 upward revisions: {summary.get('s13')}
S14 upward revisions: {summary.get('s14')}
S15 joint upward revisions: {summary.get('s15')}

A blocked or withdrawn state requires a fresh baseline. Equal timestamps do not create revisions.
"""
    )
    validation_verdict = scored.get("extraction_validation_verdict")
    engineering = feasibility_decision(
        bool(scored.get("integrity_ok")),
        True,
        int(summary.get("accepted_annual") or 0),
        int(summary.get("accepted_validation") or 0),
        repeats,
        int(summary.get("revisions") or 0),
        int(summary.get("ambiguous") or 0) > 0,
    )
    (REPORT / "VALIDATION_READINESS.md").write_text(
        f"""# V12.3 validation readiness

Accepted validation predictions: {summary.get('accepted_validation')}
Independent human reviews: {scored.get('reviewed', 0)}
Precision: UNMEASURED
Complete-record accuracy: UNMEASURED
Document-level recall: UNMEASURED

Diagnostic review is separate from validation and is launched with:

```bash
python3 -m src.event_alpha_v123.run --phase diagnostic-review
```
"""
    )
    (REPORT / "DECISION.md").write_text(
        f"""# Event Alpha V12.3 Decision

Engineering verdict: **{engineering}**
Extraction validation verdict: **{validation_verdict}**

Accepted annual forecasts: {summary.get('accepted_annual')}
Accepted validation predictions: {summary.get('accepted_validation')}
Preliminary S13/S14/S15: {summary.get('s13')}/{summary.get('s14')}/{summary.get('s15')}
Largest waterfall losses: {bottleneck}

No returns were calculated. Nothing was pushed, merged, or deployed.
"""
    )
    return {"status": "REPORTED", "engineering_verdict": engineering, "extraction_validation_verdict": validation_verdict}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["diagnose", "prepare", "score", "report", "diagnostic-review"], required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)
    if args.phase == "diagnose":
        result = diagnose()
    elif args.phase == "prepare":
        result = prepare()
    elif args.phase == "score":
        result = score()
    elif args.phase == "report":
        result = report()
    else:
        serve()
        return 0
    print(json.dumps({k: result[k] for k in result if k not in {"fiscal_audit", "region_counts"}}, default=str))
    return 0 if result.get("status") not in {"DATA_BLOCKED", "NOT_IMPLEMENTED"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
