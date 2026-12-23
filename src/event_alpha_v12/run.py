"""Resumable CLI runner for Event Alpha V12 (pilot / validation / all)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd

from src.event_alpha_v12.config import V12Config
from src.event_alpha_v12.extraction_validation import (
    evaluate_human_labels,
    generate_review_sheet,
    run_synthetic_validation,
)
from src.event_alpha_v12.guidance_history import build_revision_history, prepare_guidance_for_history
from src.event_alpha_v12.guidance_parser import RECORD_COLUMNS, parse_guidance_html
from src.event_alpha_v12.portfolio import check_portfolio_eligibility, run_v12_portfolios_if_eligible
from src.event_alpha_v12.reporting import (
    write_ambiguity_summary_csv,
    write_decision_md,
    write_document_coverage,
    write_extraction_audit,
    write_frozen_protocol,
    write_revision_coverage_csv,
)
from src.event_alpha_v12.sec_documents import fetch_manifest, select_pilot_manifest
from src.event_alpha_v12.signals import build_v12_signals


def run_pilot(cfg: V12Config) -> dict[str, Any]:
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    cfg.report_dir.mkdir(parents=True, exist_ok=True)
    cfg.sec_cache_dir.mkdir(parents=True, exist_ok=True)

    write_frozen_protocol(cfg.report_dir / "FROZEN_PROTOCOL.md")

    manifest_path = cfg.out_dir / "document_manifest.parquet"
    if manifest_path.is_file():
        manifest = pd.read_parquet(manifest_path)
    else:
        manifest = select_pilot_manifest(
            cfg.earnings_8k_path,
            cfg.universe_path,
            pit_snapshots_path=cfg.pit_snapshots_path if cfg.pit_snapshots_path.is_file() else None,
            n_docs=cfg.pilot_size,
            seed=cfg.seed,
        )
        manifest.to_parquet(manifest_path, index=False)

    metas, paused, pause_reason = fetch_manifest(manifest, cfg)
    meta_df = pd.DataFrame(metas) if metas else pd.DataFrame()
    if not meta_df.empty:
        meta_cols = ["status", "source_document", "source_hash", "form_verified", "item_202_verified", "candidate_count", "cache_hit"]
        base_manifest = manifest.drop(columns=[c for c in manifest.columns if c in meta_cols or c.endswith(("_x", "_y"))], errors="ignore")
        merged = base_manifest.merge(
            meta_df[["accession_number"] + meta_cols],
            on="accession_number",
            how="left",
        )
        merged.to_parquet(manifest_path, index=False)
    else:
        merged = manifest

    write_document_coverage(merged, metas, paused, pause_reason, cfg.report_dir / "DOCUMENT_COVERAGE.md")

    # Deterministic extraction across all cached verified exhibits
    all_records: list[dict[str, Any]] = []
    parser_errors: list[dict[str, Any]] = []
    for meta in metas:
        ex_path_str = meta.get("cached_exhibit_path", "")
        if not ex_path_str:
            continue
        ex_path = Path(ex_path_str)
        if not ex_path.is_file():
            continue
        try:
            html_bytes = ex_path.read_bytes()
            rec_meta = {
                "issuer_id": meta.get("issuer_id", ""),
                "ticker": meta.get("ticker", ""),
                "cik": meta.get("cik", ""),
                "accession_number": meta.get("accession_number", ""),
                "acceptance_timestamp": meta.get("acceptance_timestamp", ""),
                "known_at": meta.get("acceptance_timestamp", ""),
                "source_document": meta.get("source_document", ""),
                "source_hash": meta.get("source_hash", ""),
            }
            recs = parse_guidance_html(html_bytes, rec_meta)
            all_records.extend(recs)
        except Exception as exc:
            parser_errors.append({
                "accession_number": meta.get("accession_number", ""),
                "source_document": meta.get("source_document", ""),
                "error": f"{type(exc).__name__}: {str(exc)[:200]}",
            })

    records_df = pd.DataFrame(all_records) if all_records else pd.DataFrame(columns=RECORD_COLUMNS)
    records_df.to_parquet(cfg.out_dir / "extraction_records.parquet", index=False)
    err_df = pd.DataFrame(parser_errors) if parser_errors else pd.DataFrame(columns=["accession_number", "source_document", "error"])
    err_df.to_csv(cfg.out_dir / "parser_errors.csv", index=False)

    # Align revision history strictly on non-ambiguous accepted records (pre-human-review screening only)
    clean_df, rejected_df = prepare_guidance_for_history(records_df, allow_high_confidence=True)
    revisions_df = build_revision_history(clean_df) if not clean_df.empty else pd.DataFrame()
    revisions_df.to_parquet(cfg.out_dir / "revision_history.parquet", index=False)
    rejected_df.to_parquet(cfg.out_dir / "rejected_history.parquet", index=False)

    signals = build_v12_signals(revisions_df)
    write_revision_coverage_csv(records_df, revisions_df, signals, cfg.report_dir / "GUIDANCE_REVISION_COVERAGE.csv")
    write_ambiguity_summary_csv(records_df, rejected_df, cfg.report_dir / "AMBIGUITY_SUMMARY.csv")

    verified_cnt = sum(1 for m in metas if m.get("status") in {"VERIFIED_EX99_1", "AMBIGUOUS_EXHIBITS"})
    summary = {
        "attempted": len(metas),
        "verified_exhibits": verified_cnt,
        "extracted_records": len(records_df),
        "ambiguous_records": int((records_df["confidence_class"] == "AMBIGUOUS").sum()) if not records_df.empty else 0,
        "revisions_total": len(revisions_df),
        "paused": paused,
        "pause_reason": pause_reason,
        "unique_issuers": int(manifest["issuer_id"].nunique()) if not manifest.empty else 0,
    }
    (cfg.out_dir / "pilot_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"PILOT_DONE attempted={summary['attempted']} verified={summary['verified_exhibits']} records={summary['extracted_records']} ambiguous={summary['ambiguous_records']} revisions={summary['revisions_total']} paused={paused}")
    return summary


def run_validation(cfg: V12Config) -> dict[str, Any]:
    rec_path = cfg.out_dir / "extraction_records.parquet"
    rev_path = cfg.out_dir / "revision_history.parquet"
    rej_path = cfg.out_dir / "rejected_history.parquet"
    man_path = cfg.out_dir / "document_manifest.parquet"

    records = pd.read_parquet(rec_path) if rec_path.is_file() else pd.DataFrame(columns=RECORD_COLUMNS)
    revisions = pd.read_parquet(rev_path) if rev_path.is_file() else pd.DataFrame()
    rejected = pd.read_parquet(rej_path) if rej_path.is_file() else pd.DataFrame()
    manifest = pd.read_parquet(man_path) if man_path.is_file() else pd.DataFrame()

    synth = run_synthetic_validation()
    review_csv = cfg.out_dir / "REVIEW_REQUIRED.csv"
    if not review_csv.is_file():
        generate_review_sheet(records, manifest, review_csv, target_n=cfg.min_review_records, seed=cfg.seed)

    human = evaluate_human_labels(review_csv, min_precision=cfg.min_precision_gate, min_exact=cfg.min_exact_accuracy_gate)
    write_extraction_audit(records, revisions, rejected, synth, human, review_csv, cfg.report_dir / "EXTRACTION_AUDIT.md")

    val_out = {"synthetic": synth, "human": human, "review_csv": str(review_csv)}
    (cfg.out_dir / "validation_summary.json").write_text(json.dumps(val_out, indent=2), encoding="utf-8")
    print(f"VALIDATION_DONE synth_f1={synth['f1']} human_status={human['status']} labeled={human['labeled_rows']}")
    return val_out


def run_all(cfg: V12Config) -> dict[str, Any]:
    pilot_sum = run_pilot(cfg)
    val_sum = run_validation(cfg)

    rev_path = cfg.out_dir / "revision_history.parquet"
    revisions = pd.read_parquet(rev_path) if rev_path.is_file() else pd.DataFrame()
    signals = build_v12_signals(revisions)

    ann_rev = 0
    ann_eps = 0
    if not revisions.empty:
        ann = revisions.loc[revisions["period_type"].astype(str).str.upper() == "ANNUAL"]
        ann_rev = int((ann["metric"].astype(str).str.upper() == "REVENUE").sum())
        ann_eps = int((ann["metric"].astype(str).str.upper() == "EPS").sum())
    joint_up = int(len(signals.get("S15", pd.DataFrame())))

    human_status = val_sum["human"]["status"]
    if pilot_sum.get("paused") and pilot_sum.get("verified_exhibits", 0) == 0:
        verdict = "DATA_BLOCKED"
        blocker = f"SEC EDGAR access paused: {pilot_sum.get('pause_reason', 'HTTP 403/429')}"
        next_action = "Wait for SEC rate-limit window reset or inspect SEC_USER_AGENT, then re-run --phase pilot."
    elif human_status != "VALIDATED":
        verdict = "HUMAN_REVIEW_REQUIRED"
        blocker = "No independently labeled real-filing validation records exist yet; Section 9 & 14 prohibit return backtesting before extraction validation."
        next_action = f"Complete human labels in {cfg.out_dir / 'REVIEW_REQUIRED.csv'} and re-run --phase validation && --phase all."
    elif max(ann_rev, ann_eps) < cfg.min_events_gate:
        verdict = "INSUFFICIENT_COVERAGE"
        blocker = f"Only {ann_rev} annual revenue and {ann_eps} annual EPS revisions (< {cfg.min_events_gate} gate)."
        next_action = "Run controlled expansion up to 1,000 verified U0 filings after human extraction validation."
    else:
        elig = check_portfolio_eligibility(val_sum["human"], {}, cfg)
        _ = run_v12_portfolios_if_eligible(elig, cfg)
        verdict = "CONTINUE_RESEARCH"
        blocker = "Event-study return pass required prior to portfolio integration."
        next_action = "Execute Phase H matched-control event study on validated records."

    decision_summary = {
        "attempted": pilot_sum["attempted"],
        "verified_exhibits": pilot_sum["verified_exhibits"],
        "extracted_records": pilot_sum["extracted_records"],
        "ambiguous_records": pilot_sum["ambiguous_records"],
        "annual_rev_revisions": ann_rev,
        "annual_eps_revisions": ann_eps,
        "joint_up_revisions": joint_up,
        "unique_issuers": pilot_sum["unique_issuers"],
        "measured_accuracy": "UNMEASURED" if val_sum["human"]["labeled_rows"] == 0 else str(val_sum["human"].get("exact_complete_record_accuracy")),
        "human_review_required": human_status != "VALIDATED",
        "event_study_ready": False,
        "portfolios_run": False,
        "blocker": blocker,
        "next_action": next_action,
    }
    write_decision_md(verdict, decision_summary, cfg.report_dir / "DECISION.md")
    print(f"ALL_DONE verdict={verdict} ann_rev={ann_rev} ann_eps={ann_eps} joint_up={joint_up}")
    return {"verdict": verdict, **decision_summary}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Event Alpha V12 SEC Guidance Revision Runner")
    parser.add_argument("--phase", choices=["pilot", "validation", "all"], default="all")
    args = parser.parse_args(argv)
    cfg = V12Config()
    if args.phase == "pilot":
        run_pilot(cfg)
    elif args.phase == "validation":
        run_validation(cfg)
    else:
        run_all(cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
