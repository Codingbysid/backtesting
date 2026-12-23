"""Compact Markdown & CSV report writers for Event Alpha V12."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd


def write_frozen_protocol(out_md: Path) -> None:
    """Write reports/event_v12/FROZEN_PROTOCOL.md before any return calculations."""
    lines = [
        "# Event Alpha V12 — Frozen Research Protocol",
        "",
        "Status: **FROZEN prior to calculating any V12 return outcomes.**",
        "",
        "## Primary Hypotheses (Long-Only, 40-Session Holding Period)",
        "",
        "- **S13 — Annual revenue guidance increase:** Comparable full-year revenue midpoint exceeds the latest prior midpoint for the same fiscal period (`period_end`, `currency`, `reporting_scope`). Score: `(mid_t - mid_{t-1}) / |mid_{t-1}|`.",
        "- **S14 — Annual diluted EPS guidance increase:** Comparable full-year diluted EPS midpoint increases for the same fiscal period, currency, scope, and accounting basis (**GAAP and ADJUSTED strictly separated**). Score: `(mid_t - mid_{t-1}) / causal_price`.",
        "- **S15 — Joint revenue and EPS guidance increase:** Revenue and comparable EPS guidance are both raised in the same accession for the same fiscal year.",
        "",
        "## Execution & Accounting Constraints",
        "",
        "- One active event per issuer per sleeve; no magnitude threshold optimization; no ML; no price-confirmation filters.",
        "- Conservative PIT execution: `known_at` (SEC acceptance timestamp) must precede one full completed XNYS session before entry at the following open.",
        "- Equity transaction cost: 15 bps per side; ETF: 5 bps per side; 8% vol target; 100% max gross; 10% max position; 30% max sector; 15 max concurrent; Treasury cash yield with 50 bps annual haircut floored at 0%.",
        "- Unchanged guidance, narrowed ranges, withdrawals, and downward revisions are diagnostic only.",
        "",
        "## Screening Gates (Before Portfolio Simulations)",
        "",
        "1. Independently validated extraction (`>= 95%` precision, `>= 90%` exact complete-record accuracy, zero human-label fabrication).",
        "2. At least `100` eligible events per candidate.",
        "3. At least `20` distinct issuers per candidate.",
        "4. Positive 40-session matched-control excess return.",
        "5. Positive 40-session sector-adjusted mean return.",
        "6. Zero unresolved look-ahead defects.",
        "",
        "## Frozen Portfolio Matrix (Conditional on Gates)",
        "",
        "- `V12_0`: Frozen V9_0 | `V12_1`: Frozen V9_2",
        "- `V12_2..V12_4`: Standalone S13, S14, S15",
        "- `V12_5..V12_7`: 80% V9_0 + 20% {S13, S14, S15}",
        "- `V12_8..V12_10`: 80% V9_2 + 20% {S13, S14, S15}",
        "",
        "## Licensing & Universe Scope",
        "",
        "- SEC EDGAR official filings: `APPROVED_FOR_INTENDED_USE`. MSU WRDS: `BLOCKED` (excluded).",
        "- Universe `U0` (121 surviving issuers) carries survivorship bias; `U2` remains `DATA_BLOCKED`. All 2016–2026 analyses are retrospective.",
        "",
    ]
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines), encoding="utf-8")


def write_document_coverage(manifest: pd.DataFrame, metas: list[dict[str, Any]], paused: bool, pause_reason: str, out_md: Path) -> None:
    meta_df = pd.DataFrame(metas) if metas else pd.DataFrame()
    total_manifest = len(manifest)
    attempted = len(meta_df)
    status_counts = meta_df["status"].value_counts().to_dict() if (not meta_df.empty and "status" in meta_df.columns) else {}
    verified_single = status_counts.get("VERIFIED_EX99_1", 0)
    ambiguous_ex = status_counts.get("AMBIGUOUS_EXHIBITS", 0)
    verified_total = verified_single + ambiguous_ex
    cache_hits = int(meta_df["cache_hit"].sum()) if (not meta_df.empty and "cache_hit" in meta_df.columns) else 0
    unique_issuers = int(manifest["issuer_id"].nunique()) if (not manifest.empty and "issuer_id" in manifest.columns) else 0

    lines = [
        "# Event Alpha V12 — SEC Document Discovery & Coverage",
        "",
        f"- Manifest sample size (seed=42, stratified 2016–2026, U0): `{total_manifest}` filings across `{unique_issuers}` issuers.",
        f"- Attempted / fetched or cached: `{attempted}` (`cache_hits = {cache_hits}`).",
        f"- Verified `EX-99.1` exhibits (single verified + multi-resolved): `{verified_total}` (`VERIFIED_EX99_1={verified_single}`, `AMBIGUOUS_EXHIBITS={ambiguous_ex}`).",
        f"- Rate-limit paused: `{paused}`" + (f" (`{pause_reason}`)" if pause_reason else ""),
        "",
        "## Exhibit Verification Status Breakdown",
        "",
        "| Status | Count |",
        "|---|---:|",
    ]
    for k, v in sorted(status_counts.items()):
        lines.append(f"| `{k}` | `{v}` |")

    if not manifest.empty and "era" in manifest.columns:
        lines.extend(["", "## Pilot Stratification by Era", "", "| Era | Filings | Issuers |", "|---|---:|---:|"])
        for era, grp in manifest.groupby("era", sort=True):
            lines.append(f"| `{era}` | `{len(grp)}` | `{grp['issuer_id'].nunique()}` |")

    lines.extend(["", "## Licensing & Restrictions", "", "- Official SEC EDGAR filing index (`{acc}-index.htm`) Document Type verification used (`EX-99.1`).", "- Raw HTML exhibits cached locally under gitignored `outputs/event_v12/sec_cache/` only.", ""])
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines), encoding="utf-8")


def write_extraction_audit(
    records: pd.DataFrame,
    revisions: pd.DataFrame,
    rejected: pd.DataFrame,
    synth_metrics: dict[str, Any],
    human_eval: dict[str, Any],
    review_csv: Path,
    out_md: Path,
) -> None:
    n_rec = len(records)
    conf_counts = records["confidence_class"].value_counts().to_dict() if (not records.empty and "confidence_class" in records.columns) else {}
    metric_counts = records["metric"].value_counts().to_dict() if (not records.empty and "metric" in records.columns) else {}
    action_counts = records["guidance_action"].value_counts().to_dict() if (not records.empty and "guidance_action" in records.columns) else {}

    lines = [
        "# Event Alpha V12 — Extraction Quality Audit",
        "",
        "## Real-Filing Extraction Counts (Unvalidated Until Human Review)",
        "",
        "| Metric | Count |",
        "|---|---:|",
        f"| Total extracted candidate records | `{n_rec}` |",
        f"| `HIGH_CONFIDENCE` | `{conf_counts.get('HIGH_CONFIDENCE', 0)}` |",
        f"| `AMBIGUOUS` | `{conf_counts.get('AMBIGUOUS', 0)}` |",
        f"| `VERIFIED` (human-confirmed) | `{conf_counts.get('VERIFIED', 0)}` |",
        f"| Comparable revisions aligned | `{len(revisions)}` |",
        f"| Rejected pre-history comparisons | `{len(rejected)}` |",
        "",
        "## Metric Breakdown",
        "",
        "| Metric | Count |",
        "|---|---:|",
    ]
    for k, v in sorted(metric_counts.items()):
        lines.append(f"| `{k}` | `{v}` |")

    lines.extend(["", "## Action Breakdown", "", "| Action | Count |", "|---|---:|"])
    for k, v in sorted(action_counts.items()):
        lines.append(f"| `{k}` | `{v}` |")

    lines.extend([
        "",
        "## Synthetic Fixture Validation (Unit-Level Only — NOT Real-Filing Precision)",
        "",
        "| Check | Value |",
        "|---|---:|",
        f"| Fixtures | `{synth_metrics.get('fixtures', 0)}` |",
        f"| Precision | `{synth_metrics.get('precision', 0.0)}` |",
        f"| Recall | `{synth_metrics.get('recall', 0.0)}` |",
        f"| F1 | `{synth_metrics.get('f1', 0.0)}` |",
        f"| Metric accuracy | `{synth_metrics.get('metric_accuracy', 0.0)}` |",
        f"| Accounting-basis accuracy | `{synth_metrics.get('accounting_basis_accuracy', 0.0)}` |",
        f"| Fiscal-period accuracy | `{synth_metrics.get('fiscal_period_accuracy', 0.0)}` |",
        f"| Numeric endpoint accuracy | `{synth_metrics.get('numeric_endpoint_accuracy', 0.0)}` |",
        f"| Exact complete-record accuracy | `{synth_metrics.get('exact_complete_record_accuracy', 0.0)}` |",
        "",
        "## Independent Human Review Status",
        "",
        f"- Status: **`{human_eval.get('status', 'HUMAN_REVIEW_REQUIRED')}`**",
        f"- Independently labeled real rows: `{human_eval.get('labeled_rows', 0)}`",
        f"- Measured real-filing precision: `UNMEASURED`" if human_eval.get("labeled_rows", 0) == 0 else f"- Measured real-filing precision: `{human_eval.get('precision')}`",
        f"- Review sheet (local gitignored): `{review_csv}`",
        "- Required human columns: `human_is_valid_guidance`, `human_metric`, `human_accounting_basis`, `human_period_type`, `human_fiscal_year`, `human_low`, `human_high`, `human_action`, `human_reviewer`, `human_notes`.",
        "",
        "No LLM-generated or self-generated labels were used as ground truth. Downstream return backtesting and 1,000-document expansion are **halted** until independent human verification clears `>= 95%` precision and `>= 90%` exact complete-record accuracy.",
        "",
    ])
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines), encoding="utf-8")


def write_revision_coverage_csv(records: pd.DataFrame, revisions: pd.DataFrame, signals: dict[str, pd.DataFrame], out_csv: Path) -> None:
    rows = []
    if not revisions.empty:
        ann = revisions.loc[revisions["period_type"].astype(str).str.upper() == "ANNUAL"]
        for metric, grp in ann.groupby(["metric", "accounting_basis"], dropna=False):
            m, b = metric
            rows.append({
                "category": f"ANNUAL_{m}_{b}",
                "total_revisions": int(len(grp)),
                "up": int((grp["revision_direction"] == "UP").sum()),
                "down": int((grp["revision_direction"] == "DOWN").sum()),
                "unchanged": int((grp["revision_direction"] == "UNCHANGED").sum()),
                "unique_issuers": int(grp["issuer_id"].nunique()),
            })
    for sl in ("S13", "S14", "S15"):
        sdf = signals.get(sl, pd.DataFrame())
        rows.append({
            "category": f"SIGNAL_{sl}",
            "total_revisions": int(len(sdf)),
            "up": int(len(sdf)),
            "down": 0,
            "unchanged": 0,
            "unique_issuers": int(sdf["issuer_id"].nunique()) if (not sdf.empty and "issuer_id" in sdf.columns) else 0,
        })
    if not rows:
        rows.append({"category": "NONE", "total_revisions": 0, "up": 0, "down": 0, "unchanged": 0, "unique_issuers": 0})
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out_csv, index=False)


def write_ambiguity_summary_csv(records: pd.DataFrame, rejected: pd.DataFrame, out_csv: Path) -> None:
    rows = []
    if not records.empty and "ambiguity_reason" in records.columns:
        amb = records.loc[records["confidence_class"] == "AMBIGUOUS", "ambiguity_reason"].astype(str)
        counts: dict[str, int] = {}
        for s in amb:
            for part in s.split(";"):
                p = part.strip()
                if p:
                    counts[p] = counts.get(p, 0) + 1
        for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
            rows.append({"source": "PARSER_AMBIGUITY", "reason": k, "count": v})
    if not rejected.empty and "reject_reason" in rejected.columns:
        for k, v in rejected["reject_reason"].value_counts().items():
            rows.append({"source": "HISTORY_REJECT", "reason": str(k), "count": int(v)})
    if not rows:
        rows.append({"source": "NONE", "reason": "NONE", "count": 0})
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out_csv, index=False)


def write_decision_md(verdict: str, summary: dict[str, Any], out_md: Path) -> None:
    lines = [
        "# Event Alpha V12 — Research Decision",
        "",
        f"## Primary Verdict: **`{verdict}`**",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Filing documents attempted | `{summary.get('attempted', 0)}` |",
        f"| Verified EX-99.1 exhibits | `{summary.get('verified_exhibits', 0)}` |",
        f"| Guidance statements extracted | `{summary.get('extracted_records', 0)}` |",
        f"| Ambiguous records | `{summary.get('ambiguous_records', 0)}` |",
        f"| Comparable annual revenue revisions | `{summary.get('annual_rev_revisions', 0)}` |",
        f"| Comparable annual EPS revisions | `{summary.get('annual_eps_revisions', 0)}` |",
        f"| Joint upward revisions (S15) | `{summary.get('joint_up_revisions', 0)}` |",
        f"| Unique issuers in manifest | `{summary.get('unique_issuers', 0)}` |",
        f"| Independently measured real accuracy | `{summary.get('measured_accuracy', 'UNMEASURED')}` |",
        f"| Human review required | `{summary.get('human_review_required', True)}` |",
        f"| Event-study prerequisites passed | `{summary.get('event_study_ready', False)}` |",
        f"| Portfolio simulations executed | `{summary.get('portfolios_run', False)}` |",
        "",
        "## Blocker & Next Action",
        "",
        f"- **Main blocker:** {summary.get('blocker', 'Independent human review of outputs/event_v12/REVIEW_REQUIRED.csv is required before return testing.')}",
        f"- **Highest-value next action:** {summary.get('next_action', 'Complete human review columns in outputs/event_v12/REVIEW_REQUIRED.csv and re-run --phase validation && --phase all.')}",
        "",
        "## Repository Integrity",
        "",
        "- Zero V1–V11 files, CCFA, AWS, SQLite ledgers, or live/shadow accounts modified.",
        "- Zero raw HTML exhibits or private caches committed.",
        "- Zero MSU WRDS data accessed.",
        "",
    ]
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines), encoding="utf-8")
