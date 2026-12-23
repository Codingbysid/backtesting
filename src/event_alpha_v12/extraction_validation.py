"""Extraction quality validation, synthetic fixtures & human review gate."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.event_alpha_v12.guidance_parser import parse_guidance_html

HUMAN_REVIEW_COLUMNS = [
    "human_is_valid_guidance",
    "human_metric",
    "human_accounting_basis",
    "human_period_type",
    "human_fiscal_year",
    "human_low",
    "human_high",
    "human_action",
    "human_reviewer",
    "human_notes",
]


def build_synthetic_eval_fixtures() -> list[dict[str, Any]]:
    """Deterministic synthetic HTML evaluation fixtures separate from unit tests."""
    return [
        {
            "fixture_id": "SYN_01_ANNUAL_REV_RAISE",
            "html": "<html><body><h2>Full Year 2024 Outlook</h2><p>The company now expects full-year 2024 total revenue of $12.5 billion to $13.0 billion.</p></body></html>",
            "meta": {"issuer_id": "SYN1", "ticker": "SYNA", "cik": 1, "accession_number": "0000000001-24-000001", "acceptance_timestamp": "2024-05-01T12:00:00Z", "known_at": "2024-05-01T12:00:00Z"},
            "expected": [{"metric": "REVENUE", "accounting_basis": "NOT_APPLICABLE", "period_type": "ANNUAL", "fiscal_year": 2024, "low": 12.5e9, "high": 13.0e9}],
        },
        {
            "fixture_id": "SYN_02_ANNUAL_GAAP_EPS",
            "html": "<html><body><p>For fiscal year 2024, management expects GAAP diluted EPS of $4.10 to $4.35.</p></body></html>",
            "meta": {"issuer_id": "SYN2", "ticker": "SYNB", "cik": 2, "accession_number": "0000000002-24-000001", "acceptance_timestamp": "2024-05-01T12:00:00Z", "known_at": "2024-05-01T12:00:00Z"},
            "expected": [{"metric": "EPS", "accounting_basis": "GAAP", "period_type": "ANNUAL", "fiscal_year": 2024, "low": 4.10, "high": 4.35}],
        },
        {
            "fixture_id": "SYN_03_ANNUAL_ADJ_EPS",
            "html": "<html><body><p>Management raises full-year 2024 adjusted diluted EPS guidance to $5.20 to $5.40.</p></body></html>",
            "meta": {"issuer_id": "SYN3", "ticker": "SYNC", "cik": 3, "accession_number": "0000000003-24-000001", "acceptance_timestamp": "2024-05-01T12:00:00Z", "known_at": "2024-05-01T12:00:00Z"},
            "expected": [{"metric": "EPS", "accounting_basis": "ADJUSTED", "period_type": "ANNUAL", "fiscal_year": 2024, "low": 5.20, "high": 5.40}],
        },
        {
            "fixture_id": "SYN_04_NEG_ACTUAL_ONLY",
            "html": "<html><body><h2>Q1 2024 Results</h2><p>First quarter net sales totaled $3.1 billion to $3.2 billion on a pro forma historical basis for the three months ended March 31, 2024.</p></body></html>",
            "meta": {"issuer_id": "SYN4", "ticker": "SYND", "cik": 4, "accession_number": "0000000004-24-000001", "acceptance_timestamp": "2024-05-01T12:00:00Z", "known_at": "2024-05-01T12:00:00Z"},
            "expected": [],
        },
        {
            "fixture_id": "SYN_05_NEG_SAFE_HARBOR",
            "html": "<html><body><p>Forward-looking statements: under the Private Securities Litigation Reform Act, actual results may differ materially from expected revenue of $5 billion to $6 billion.</p></body></html>",
            "meta": {"issuer_id": "SYN5", "ticker": "SYNE", "cik": 5, "accession_number": "0000000005-24-000001", "acceptance_timestamp": "2024-05-01T12:00:00Z", "known_at": "2024-05-01T12:00:00Z"},
            "expected": [],
        },
        {
            "fixture_id": "SYN_06_QUARTERLY_REV",
            "html": "<html><body><p>For the second quarter of 2024, the company expects net sales of $800 million to $850 million.</p></body></html>",
            "meta": {"issuer_id": "SYN6", "ticker": "SYNF", "cik": 6, "accession_number": "0000000006-24-000001", "acceptance_timestamp": "2024-05-01T12:00:00Z", "known_at": "2024-05-01T12:00:00Z"},
            "expected": [{"metric": "REVENUE", "accounting_basis": "NOT_APPLICABLE", "period_type": "QUARTERLY", "fiscal_year": 2024, "low": 800e6, "high": 850e6}],
        },
        {
            "fixture_id": "SYN_07_PRIOR_VS_NEW",
            "html": "<html><body><p>Management expects full-year 2024 net sales of $10.0 billion to $10.5 billion, compared to prior guidance of $9.5 billion to $9.9 billion.</p></body></html>",
            "meta": {"issuer_id": "SYN7", "ticker": "SYNG", "cik": 7, "accession_number": "0000000007-24-000001", "acceptance_timestamp": "2024-05-01T12:00:00Z", "known_at": "2024-05-01T12:00:00Z"},
            "expected": [{"metric": "REVENUE", "accounting_basis": "NOT_APPLICABLE", "period_type": "ANNUAL", "fiscal_year": 2024, "low": 10.0e9, "high": 10.5e9}],
        },
        {
            "fixture_id": "SYN_08_WITHDRAWAL",
            "html": "<html><body><p>Due to macroeconomic uncertainty, the company withdraws its full-year 2024 revenue guidance.</p></body></html>",
            "meta": {"issuer_id": "SYN8", "ticker": "SYNH", "cik": 8, "accession_number": "0000000008-24-000001", "acceptance_timestamp": "2024-05-01T12:00:00Z", "known_at": "2024-05-01T12:00:00Z"},
            "expected": [{"metric": "REVENUE", "accounting_basis": "NOT_APPLICABLE", "period_type": "ANNUAL", "fiscal_year": 2024, "low": None, "high": None, "action": "WITHDRAWN"}],
        },
    ]


def run_synthetic_validation() -> dict[str, Any]:
    """Evaluate parser on separate deterministic synthetic fixtures (NOT real-world precision)."""
    fixtures = build_synthetic_eval_fixtures()
    tp = fp = fn = 0
    metric_ok = period_ok = basis_ok = num_ok = exact_ok = 0
    total_expected = 0

    for fx in fixtures:
        preds = [r for r in parse_guidance_html(fx["html"], fx["meta"]) if r["confidence_class"] in {"HIGH_CONFIDENCE", "VERIFIED"}]
        exps = fx["expected"]
        total_expected += len(exps)

        matched_pred: set[int] = set()
        for ex in exps:
            found_i = None
            for i, p in enumerate(preds):
                if i in matched_pred:
                    continue
                if p["metric"] == ex["metric"] and p["period_type"] == ex["period_type"]:
                    found_i = i
                    break
            if found_i is None:
                fn += 1
                continue
            matched_pred.add(found_i)
            tp += 1
            p = preds[found_i]
            m_ok = p["metric"] == ex["metric"]
            b_ok = p["accounting_basis"] == ex["accounting_basis"]
            pe_ok = p["period_type"] == ex["period_type"] and p["fiscal_year"] == ex["fiscal_year"]
            if ex["low"] is None and ex["high"] is None:
                n_ok = p["guidance_action"] == ex.get("action", "WITHDRAWN")
            else:
                n_ok = (
                    p["guidance_low"] is not None
                    and p["guidance_high"] is not None
                    and abs(p["guidance_low"] - ex["low"]) <= 1e-6 * max(1.0, abs(ex["low"]))
                    and abs(p["guidance_high"] - ex["high"]) <= 1e-6 * max(1.0, abs(ex["high"]))
                )
            metric_ok += int(m_ok)
            basis_ok += int(b_ok)
            period_ok += int(pe_ok)
            num_ok += int(n_ok)
            exact_ok += int(m_ok and b_ok and pe_ok and n_ok)

        fp += max(0, len(preds) - len(matched_pred))

    prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) > 0 else 0.0
    denom = max(1, total_expected)
    return {
        "source": "SYNTHETIC_FIXTURES_ONLY",
        "fixtures": len(fixtures),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
        "metric_accuracy": round(metric_ok / denom, 4),
        "accounting_basis_accuracy": round(basis_ok / denom, 4),
        "fiscal_period_accuracy": round(period_ok / denom, 4),
        "numeric_endpoint_accuracy": round(num_ok / denom, 4),
        "exact_complete_record_accuracy": round(exact_ok / denom, 4),
    }


def generate_review_sheet(
    records_df: pd.DataFrame,
    manifest_df: pd.DataFrame,
    out_csv: Path,
    target_n: int = 60,
    seed: int = 42,
) -> pd.DataFrame:
    """Create a stratified human-review CSV covering all key extraction categories & negatives."""
    rng = np.random.default_rng(seed)
    parts: list[pd.DataFrame] = []

    if not records_df.empty:
        r = records_df.copy()
        r["review_stratum"] = "OTHER"
        r.loc[(r["metric"] == "REVENUE") & (r["confidence_class"] == "HIGH_CONFIDENCE"), "review_stratum"] = "REVENUE_HIGH"
        r.loc[(r["metric"] == "EPS") & (r["accounting_basis"] == "GAAP") & (r["confidence_class"] == "HIGH_CONFIDENCE"), "review_stratum"] = "EPS_GAAP_HIGH"
        r.loc[(r["metric"] == "EPS") & (r["accounting_basis"] == "ADJUSTED") & (r["confidence_class"] == "HIGH_CONFIDENCE"), "review_stratum"] = "EPS_ADJ_HIGH"
        r.loc[r["guidance_action"] == "WITHDRAWN", "review_stratum"] = "WITHDRAWAL"
        r.loc[r["guidance_action"] == "REAFFIRMED", "review_stratum"] = "REAFFIRMATION"
        r.loc[r["confidence_class"] == "AMBIGUOUS", "review_stratum"] = "AMBIGUOUS"

        # Quotas across strata so every important category is represented
        quotas = {
            "REVENUE_HIGH": 12,
            "EPS_GAAP_HIGH": 10,
            "EPS_ADJ_HIGH": 10,
            "REAFFIRMATION": 8,
            "WITHDRAWAL": 6,
            "AMBIGUOUS": 12,
            "OTHER": 6,
        }
        chosen_idx: list[int] = []
        for strat, q in quotas.items():
            sub_idx = r.index[r["review_stratum"] == strat].tolist()
            if not sub_idx:
                continue
            take = min(q, len(sub_idx))
            picked = rng.choice(sub_idx, size=take, replace=False).tolist()
            chosen_idx.extend(picked)

        # Fill up to target_n (minus negative examples) from remaining pool
        remaining = [i for i in r.index.tolist() if i not in set(chosen_idx)]
        need = max(0, target_n - 6 - len(chosen_idx))
        if need > 0 and remaining:
            picked = rng.choice(remaining, size=min(need, len(remaining)), replace=False).tolist()
            chosen_idx.extend(picked)

        parts.append(r.loc[sorted(set(chosen_idx))].copy())

    # Add negative-example rows (verified exhibits where parser extracted 0 records)
    if not manifest_df.empty:
        accs_with_rec = set(records_df["accession_number"].astype(str).unique()) if not records_df.empty else set()
        no_rec = manifest_df.loc[~manifest_df["accession_number"].astype(str).isin(accs_with_rec)].copy()
        if "status" in no_rec.columns:
            no_rec = no_rec.loc[no_rec["status"].isin({"VERIFIED_EX99_1", "AMBIGUOUS_EXHIBITS"})]
        if not no_rec.empty:
            take = min(6, len(no_rec))
            pick = rng.choice(no_rec.index.tolist(), size=take, replace=False).tolist()
            neg_rows = []
            for idx in pick:
                nr = no_rec.loc[idx]
                neg_rows.append({
                    "review_stratum": "NEGATIVE_NO_GUIDANCE",
                    "issuer_id": nr.get("issuer_id", ""),
                    "ticker": nr.get("ticker", ""),
                    "cik": nr.get("cik", ""),
                    "accession_number": nr.get("accession_number", ""),
                    "acceptance_timestamp": str(nr.get("acceptance_utc", "")),
                    "source_document": nr.get("source_document", ""),
                    "block_id": -1,
                    "source_excerpt_reference": "[NO GUIDANCE EXTRACTED — CHECK EXHIBIT FOR FALSE NEGATIVES]",
                    "metric": "NONE",
                    "accounting_basis": "NONE",
                    "currency": "NONE",
                    "period_type": "NONE",
                    "fiscal_year": None,
                    "period_end": None,
                    "guidance_low": None,
                    "guidance_high": None,
                    "guidance_action": "NONE",
                    "confidence_class": "NEGATIVE_SAMPLE",
                    "ambiguity_reason": "",
                })
            parts.append(pd.DataFrame(neg_rows))

    sheet = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    keep_cols = [
        "review_stratum", "issuer_id", "ticker", "cik", "accession_number",
        "acceptance_timestamp", "source_document", "block_id",
        "source_excerpt_reference", "metric", "accounting_basis", "currency",
        "period_type", "fiscal_year", "period_end", "guidance_low",
        "guidance_high", "guidance_action", "confidence_class", "ambiguity_reason",
    ]
    for col in keep_cols:
        if col not in sheet.columns:
            sheet[col] = ""
    sheet = sheet[keep_cols].copy()
    for col in HUMAN_REVIEW_COLUMNS:
        sheet[col] = ""

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    sheet.to_csv(out_csv, index=False)
    return sheet


def evaluate_human_labels(review_csv: Path, min_precision: float = 0.95, min_exact: float = 0.90) -> dict[str, Any]:
    """Evaluate independently completed human labels. Never fabricates ground truth."""
    if not review_csv.is_file():
        return {"status": "HUMAN_REVIEW_REQUIRED", "labeled_rows": 0, "reason": "REVIEW_CSV_MISSING"}

    df = pd.read_csv(review_csv)
    if "human_is_valid_guidance" not in df.columns:
        return {"status": "HUMAN_REVIEW_REQUIRED", "labeled_rows": 0, "reason": "MISSING_HUMAN_COLUMNS"}

    labeled = df.loc[df["human_is_valid_guidance"].notna() & (df["human_is_valid_guidance"].astype(str).str.strip() != "")].copy()
    if len(labeled) < 1:
        return {"status": "HUMAN_REVIEW_REQUIRED", "labeled_rows": 0, "reason": "NO_INDEPENDENT_HUMAN_LABELS"}

    # Require reviewer identifier so model outputs aren't mistaken for human labels
    reviewers = labeled.get("human_reviewer", pd.Series("", index=labeled.index)).astype(str).str.strip()
    labeled = labeled.loc[reviewers != ""]
    if len(labeled) < 1:
        return {"status": "HUMAN_REVIEW_REQUIRED", "labeled_rows": 0, "reason": "MISSING_HUMAN_REVIEWER_ID"}

    tp = fp = fn = exact_ok = 0
    for _, row in labeled.iterrows():
        is_valid = str(row["human_is_valid_guidance"]).strip().upper() in {"1", "TRUE", "YES", "Y"}
        pred_acc = str(row["confidence_class"]).upper() in {"HIGH_CONFIDENCE", "VERIFIED"}
        if pred_acc and is_valid:
            tp += 1
            m_ok = str(row["metric"]).upper() == str(row["human_metric"]).strip().upper()
            b_ok = str(row["accounting_basis"]).upper() == str(row["human_accounting_basis"]).strip().upper()
            p_ok = str(row["period_type"]).upper() == str(row["human_period_type"]).strip().upper()
            exact_ok += int(m_ok and b_ok and p_ok)
        elif pred_acc and not is_valid:
            fp += 1
        elif (not pred_acc) and is_valid:
            fn += 1

    prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) > 0 else 0.0
    exact = exact_ok / max(1, tp + fp)
    passed = prec >= min_precision and exact >= min_exact
    return {
        "status": "VALIDATED" if passed else "QUALITY_GATE_FAILED",
        "labeled_rows": int(len(labeled)),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
        "exact_complete_record_accuracy": round(exact, 4),
        "passed_gate": bool(passed),
    }
