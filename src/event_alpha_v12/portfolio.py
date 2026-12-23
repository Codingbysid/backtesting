"""Gated portfolio integration stub reusing existing V10/V9 physical share accounting."""

from __future__ import annotations

from typing import Any

import pandas as pd

from src.event_alpha_v12.config import V12_BOOKS, V12Config


def check_portfolio_eligibility(
    validation_status: dict[str, Any],
    event_study_summary: dict[str, Any],
    cfg: V12Config,
) -> dict[str, Any]:
    """Enforce Section 14 compute-saving research gates before any portfolio simulation."""
    reasons: list[str] = []
    if validation_status.get("status") != "VALIDATED":
        reasons.append(f"EXTRACTION_{validation_status.get('status', 'UNVALIDATED')}")

    eligible_sleeves: list[str] = []
    for sl, info in event_study_summary.items():
        if info.get("n_events", 0) < cfg.min_events_gate:
            continue
        if info.get("n_issuers", 0) < cfg.min_issuers_gate:
            continue
        if float(info.get("matched_excess_bps", -1.0)) <= 0:
            continue
        if float(info.get("sector_adj_bps", -1.0)) <= 0:
            continue
        eligible_sleeves.append(sl)

    if not eligible_sleeves and not reasons:
        reasons.append("NO_SLEEVE_PASSED_SCREENING_GATES")

    return {
        "run_portfolios": bool(not reasons and eligible_sleeves),
        "eligible_sleeves": eligible_sleeves,
        "blocked_reasons": reasons,
        "frozen_books": list(V12_BOOKS.keys()),
    }


def run_v12_portfolios_if_eligible(
    eligibility: dict[str, Any],
    cfg: V12Config,
) -> pd.DataFrame:
    """Only invoke V10/V9 physical accounting when prerequisites actually pass."""
    if not eligibility.get("run_portfolios", False):
        return pd.DataFrame(columns=["book_id", "status", "reason"])
    # Note: actual simulation path is wired only after human validation passes.
    return pd.DataFrame([
        {"book_id": b, "status": "READY_FOR_V10_ENGINE", "reason": "ELIGIBLE"}
        for b in V12_BOOKS
    ])
