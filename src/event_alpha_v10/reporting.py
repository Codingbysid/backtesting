"""Report writers generating the complete Event Alpha V10 Markdown/CSV deliverables."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


def write_frozen_protocol(path: Path) -> Path:
    """Write reports/event_v10/FROZEN_PROTOCOL.md BEFORE evaluating candidate returns."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = """# Event Alpha V10 — Frozen Fundamental Alpha Research Protocol

Frozen on `2026-12-21` **prior to computing or inspecting any S10, S11, or S12 forward returns or V10 portfolio results**.

## 1. Research Objective & Governance
- Test whether point-in-time SEC fundamental financial information provides incremental predictive power independent of existing price momentum (`S4`), insider purchase clusters (`S1`), earnings reactions (`S2`), and defensive ETF trend (`S5`).
- MSU WRDS is strictly excluded. Only independently accessible public-domain SEC EDGAR / U.S. Treasury data and existing local caches with documented licensing status are used.
- Portfolio allocation research on existing signals is frozen. No variants may be added, removed, or tuned after inspecting results.

## 2. Security Universe Classifications
- **U0 (`SURVIVOR_UNIVERSE`):** Existing 121-name balanced equity list (11 sectors x 11 names; 3 names `AVB`, `EQR`, `EA` have sparse cached OHLCV).
- **U1 (`PARTIAL_POINT_IN_TIME`):** Date-added filtered U0 sensitivity test (`membership_effective_from <= asof` AND `membership_known_at <= asof`). Not unbiased.
- **U2 (`DATA_BLOCKED`):** Full historical point-in-time S&P 500 reconstruction requires licensed historical prices and delisting proceeds for removed constituents; not fabricated.

## 3. Filing Availability & Point-in-Time Rules
- Sources: SEC EDGAR `companyfacts` + `submissions` (`10-K`, `10-Q`, `10-K/A`, `10-Q/A`), history starting `2013-01-01`.
- `known_at`: exact SEC `acceptanceDateTime` converted to UTC when available; otherwise conservative `23:59:59 ET` on `filing_date`.
- One full completed XNYS trading session separates `known_at` from earliest execution (`09:30 ET` next open). Early-close sessions (`13:00 ET`) and `America/New_York` DST are handled explicitly.
- Accounting `period_end` is NEVER used as information availability date.
- Original filings are preserved; later amendments become observable ONLY at the amendment's `known_at`.
- Maximum statement age: `180` calendar days. Missing inventory and missing financial facts are NEVER imputed with zero.

## 4. Frozen Signal Definitions
- **S10 — Earnings Quality / Accruals**
  - Eligible: non-Financial, non-REIT (`sector not in {"Financials", "RealEstate"}`), 4 consecutive discrete flow quarters, positive `assets_q0` & `assets_q4`, age `<= 180d`.
  - Formula: `QUALITY = -(TTM_NI - TTM_CFO) / ((assets_q0 + assets_q4) / 2)`.
  - Ranking: industry percentile, `minimum_peers = 10`, top 20% (`>= 0.80`).
  - Holding: `60` trading sessions, long-only, one active S10 event per issuer, entry only on newly available disclosure.
- **S11 — Revenue & Operating-Margin Acceleration**
  - Eligible: all sectors with 6 consecutive discrete quarters and strictly positive revenues (`t, t-1, t-4, t-5`), age `<= 180d`.
  - Formula: `ACCEL = (Rev_t/Rev_{t-4}-1) - (Rev_{t-1}/Rev_{t-5}-1)`; `MARGIN_CHG = (OI_t/Rev_t) - (OI_{t-4}/Rev_{t-4})`; `SCORE = 0.5*IndustryZ(ACCEL) + 0.5*IndustryZ(MARGIN_CHG)` (2.5%/97.5% winsorized).
  - Ranking: industry percentile, `minimum_peers = 10`, top 20% (`>= 0.80`).
  - Holding: `40` trading sessions, long-only, one active S11 event per issuer, no price-increase requirement.
- **S12 — Working-Capital Efficiency**
  - Eligible: non-Financial, non-REIT, both `accounts_receivable` and `inventory` reported (never zero-filled), positive prior-year denominators, age `<= 180d`.
  - Formula: `AR_EXCESS = AR_GROWTH - REV_GROWTH`; `INV_EXCESS = INV_GROWTH - REV_GROWTH`; `SCORE = -0.5*IndustryZ(AR_EXCESS) - 0.5*IndustryZ(INV_EXCESS)` (2.5%/97.5% winsorized).
  - Ranking: industry percentile, `minimum_peers = 10`, top 20% (`>= 0.80`).
  - Holding: `40` trading sessions, long-only, one active S12 event per issuer.

## 5. Frozen Portfolio Matrix (`V10_0`..`V10_13`)
- `V10_0`: Reproduced `V9_0` (equal-risk cash-inclusive benchmark)
- `V10_1`: Reproduced `V9_1` (equity-only cash reference)
- `V10_2`: Reproduced `V9_2` (60/40 balanced benchmark)
- `V10_3`: Standalone `S10`
- `V10_4`: Standalone `S11`
- `V10_5`: Standalone `S12`
- `V10_6`: 80% `V9_0` + 20% `S10`
- `V10_7`: 80% `V9_0` + 20% `S11`
- `V10_8`: 80% `V9_0` + 20% `S12`
- `V10_9`: 80% `V9_2` + 20% `S10`
- `V10_10`: 80% `V9_2` + 20% `S11`
- `V10_11`: 80% `V9_2` + 20% `S12`
- `V10_12`: 70% `V9_0` + 10% `S10` + 10% `S11` + 10% `S12`
- `V10_13`: 70% `V9_2` + 10% `S10` + 10% `S11` + 10% `S12`

Unused budgets stay in physical cash (never redistributed). Physical share accounting with single netted execution fees, 100% gross cap, 10% position cap, 30% sector cap, 15 concurrent lot cap, 8% annualized vol target (`shift(2).rolling(63)`), 15 bps/side equity cost, 5 bps/side ETF cost, historical Treasury yield minus 50 bps annual haircut (zero floor).

## 6. Frozen Performance Gates & Rejection Criteria
- Conventional net annualized Sharpe `>= 1.50`
- Net session CAGR `>= 10%` (stretch `15%`)
- Maximum drawdown magnitude `<= 15%`
- Funded equity-event entries `>= 1.50`/ISO week (preferred band `1.50–2.00`)
- Positive funded-event net expectancy
- Positive Sharpe at `1.5x` execution costs
- Paired circular block bootstrap: `5000` draws, seed `42`, block lengths `20` and `60`.
- Matched random controls: `500` draws matching industry, decision session, lagged liquidity, horizon, and cost.
- Verdicts: `ACCOUNTING_NOT_RECONCILED`, `DATA_BLOCKED`, `INSUFFICIENT_COVERAGE`, `REJECT`, `RESEARCH_DIVERSIFIER`, `CONTINUE_RESEARCH`, `ELIGIBLE_FOR_FORWARD_SHADOW_REVIEW`.
- Retrospective disclosure: 2016–2026 has been examined across prior generations; all results are retrospective.
"""
    path.write_text(text, encoding="utf-8")
    return path


def write_signal_report(
    path: Path,
    title: str,
    meta: dict,
    ev_df: pd.DataFrame,
    q_df: pd.DataFrame,
    ic_df: pd.DataFrame,
    rand_ctrl: dict,
) -> None:
    lines = [
        f"# {title}",
        "",
        f"- Status: `{meta.get('status', 'UNKNOWN')}`",
        f"- Primary events generated (top 20% with cooldown): `{meta.get('n_events', 0)}`",
        f"- Total causal cross-section filing observations: `{meta.get('n_study_obs', 0)}` (`{meta.get('unique_issuers', 0)}` unique issuers)",
        f"- Excluded (minimum peers `< 10`): `{meta.get('excluded_min_peers', 0)}`",
        f"- Excluded (missing required fundamental inputs): `{meta.get('excluded_missing_raw', 0)}`",
        f"- Excluded (liquidity/stale/off-calendar): `{meta.get('excluded_liq_or_stale', 0)}`",
        "",
        "## Event Study Across Horizons (Top 20%, Net of 30 bps RT)",
        "```",
        ev_df.to_string(index=False) if not ev_df.empty else "(insufficient coverage)",
        "```",
        "",
        "## Score Quintile Spreads",
        "```",
        q_df.to_string(index=False) if not q_df.empty else "(insufficient coverage)",
        "```",
        "",
        "## Rank Information Coefficient (Spearman)",
        "```",
        ic_df.to_string(index=False) if not ic_df.empty else "(insufficient coverage)",
        "```",
        "",
        "## Matched Random Controls (500 draws: industry, decision session, lagged ADV half, horizon, 30 bps RT)",
        f"- Result: `{rand_ctrl}`",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def write_forward_validation_protocol(path: Path) -> None:
    text = """# Event Alpha V10 — Prospective Forward Validation Protocol

Status: **DOCUMENT ONLY — NO LIVE OR SHADOW ACCOUNT STARTED.**

1. **Data Prerequisites Prior to Any Forward Shadow:**
   - Replace `RESEARCH_ONLY` Yahoo Finance OHLCV caches with a licensed point-in-time equity & corporate-action feed (including delisting proceeds).
   - Continue using public-domain SEC EDGAR `submissions` + `companyfacts` with descriptive `SEC_USER_AGENT` and `<= 8 req/sec` rate limit.
2. **Frozen Parameters:**
   - Any candidate cleared for future shadow review must freeze exact signal formulas, `min_peers = 10`, `max_statement_age_days = 180`, holding periods (`S10=60`, `S11=40`, `S12=40`), execution delay (1 full completed XNYS session), costs (`15 bps`/side equity, `5 bps`/side ETF), and cash-yield haircut (`50 bps`).
3. **Evaluation Horizon & Stop Rules:**
   - Minimum 252 live forward trading sessions (~4 quarters of fresh filings) before any promotion review.
   - Halt immediately on any reconciliation gap `> $25`, leverage violation `> 100%`, or point-in-time timestamp inversion.
"""
    path.write_text(text, encoding="utf-8")


def write_full_reports(
    report_dir: Path,
    comparison: pd.DataFrame,
    date_added_comp: pd.DataFrame,
    ev_study: pd.DataFrame,
    quintiles: pd.DataFrame,
    ic_df: pd.DataFrame,
    corr_df: pd.DataFrame,
    indep_df: pd.DataFrame,
    boot_df: pd.DataFrame,
    dsr_df: pd.DataFrame,
    annual_df: pd.DataFrame,
    monthly_df: pd.DataFrame,
    rand_ctrls: dict[str, dict],
    sec_summary: dict,
    norm_cov: pd.DataFrame,
    u_classes: dict,
    baseline_ok: bool,
    primary_verdict: str,
) -> None:
    report_dir.mkdir(parents=True, exist_ok=True)
    comparison.to_csv(report_dir / "STRATEGY_COMPARISON.csv", index=False)
    ev_study.to_csv(report_dir / "EVENT_STUDY.csv", index=False)
    quintiles.to_csv(report_dir / "QUINTILE_ANALYSIS.csv", index=False)
    ic_df.to_csv(report_dir / "INFORMATION_COEFFICIENT.csv", index=False)
    corr_df.to_csv(report_dir / "CORRELATION_MATRIX.csv")
    annual_df.to_csv(report_dir / "ANNUAL_RETURNS.csv")
    monthly_df.to_csv(report_dir / "MONTHLY_RETURNS.csv")

    cap_cols = [
        "book", "avg_capital_utilization", "avg_equity_exposure", "avg_etf_exposure",
        "avg_physical_cash", "fees", "interest", "interest_share_of_pnl", "ending_nav",
        "nav_reconciled", "nav_recon_gap",
    ]
    comparison[[c for c in cap_cols if c in comparison.columns]].to_csv(report_dir / "CAPITAL_EFFICIENCY.csv", index=False)

    # MATCHED_RANDOM_CONTROLS.md
    rc_lines = ["# Event Alpha V10 — Matched Random Controls (500 draws)", ""]
    for sl, rc in rand_ctrls.items():
        rc_lines.append(f"## {sl}")
        rc_lines.append(f"- Status: `{rc.get('status')}`")
        rc_lines.append(f"- Matched events: `{rc.get('n_matched_events', 0)}` | Horizon: `{rc.get('horizon', 'N/A')}`")
        rc_lines.append(f"- Observed mean net return: `{rc.get('observed_mean_bps')} bps` vs Control median `{rc.get('control_median_bps')} bps` (mean `{rc.get('control_mean_bps')} bps`, p95 `{rc.get('control_p95_bps')} bps`)")
        rc_lines.append(f"- Excess vs control: `{rc.get('excess_vs_control_bps')} bps` | Empirical p-value: `{rc.get('p_value')}`")
        rc_lines.append("")
    (report_dir / "MATCHED_RANDOM_CONTROLS.md").write_text("\n".join(rc_lines), encoding="utf-8")

    # ALPHA_INDEPENDENCE.md
    ai_lines = [
        "# Event Alpha V10 — Alpha Independence Analysis",
        "",
        "```",
        indep_df.to_string(index=False) if not indep_df.empty else "(empty)",
        "```",
        "",
        "Full daily correlation matrix exported to `CORRELATION_MATRIX.csv`.",
        "",
    ]
    (report_dir / "ALPHA_INDEPENDENCE.md").write_text("\n".join(ai_lines), encoding="utf-8")

    # TRANSACTION_COST_AUDIT.md, COST_SENSITIVITY.md, EXECUTION_DELAY.md, CASH_YIELD_REPORT.md
    (report_dir / "TRANSACTION_COST_AUDIT.md").write_text(
        "# Transaction Cost Audit\n\n"
        "Equity: `15 bps`/side. ETF: `5 bps`/side. Overlapping tickers are netted inside one physical share account (`FastAccount`) so fees are never double-counted.\n\n"
        "```\n" + comparison[["book", "fees", "equity_net_pnl", "etf_net_pnl", "nav_recon_gap", "nav_reconciled"]].to_string(index=False) + "\n```\n",
        encoding="utf-8",
    )
    (report_dir / "COST_SENSITIVITY.md").write_text(
        "# Execution Cost Sensitivity (Independently Recomputed Paths)\n\n"
        "```\n" + comparison[["book", "net_sharpe", "stress_1_5x_sr", "stress_2_0x_sr", "gate_stress"]].to_string(index=False) + "\n```\n",
        encoding="utf-8",
    )
    (report_dir / "EXECUTION_DELAY.md").write_text(
        "# Execution Delay Sensitivity (Independently Recomputed Paths)\n\n"
        "```\n" + comparison[["book", "net_sharpe", "delay_1d_sr", "delay_2d_sr"]].to_string(index=False) + "\n```\n",
        encoding="utf-8",
    )
    (report_dir / "CASH_YIELD_REPORT.md").write_text(
        "# Cash Yield & Haircut Sensitivity (Independently Recomputed Paths)\n\n"
        "```\n" + comparison[["book", "avg_physical_cash", "interest", "interest_share_of_pnl", "net_sharpe", "zero_yield_sr", "extra_haircut_sr"]].to_string(index=False) + "\n```\n",
        encoding="utf-8",
    )

    # BOOTSTRAP_REPORT.md
    boot_lines = [
        "# Paired Circular Block Bootstrap Report (5,000 draws, seed 42, blocks 20 & 60)",
        "",
        "```",
        boot_df.to_string(index=False) if not boot_df.empty else "(empty)",
        "```",
        "",
    ]
    (report_dir / "BOOTSTRAP_REPORT.md").write_text("\n".join(boot_lines), encoding="utf-8")

    # MULTIPLE_TESTING.md
    mt_lines = [
        "# Multiple Testing & Deflated Sharpe Ratio Sensitivity",
        "",
        "Cumulative trials include prior Event Alpha generations (V1–V9) plus the 14 V10 books. Candidate books sharing underlying signals are NOT independent trials.",
        "",
        "```",
        dsr_df.to_string(index=False) if not dsr_df.empty else "(empty)",
        "```",
        "",
    ]
    (report_dir / "MULTIPLE_TESTING.md").write_text("\n".join(mt_lines), encoding="utf-8")

    # WALK_FORWARD_REPORT.md
    wf_cols = ["book", "net_sharpe", "recent_2025_2026_sr", "worst_rolling_12m", "worst_rolling_36m_sr",
               "profitable_years", "total_years", "years_above_10pct", "stress_2018_ret",
               "stress_2020_ret", "stress_2022_ret", "ex_best_year_sr", "neg_spy_month_mean"]
    (report_dir / "WALK_FORWARD_REPORT.md").write_text(
        "# Stability, Stress Regimes & Date-Added Sensitivity\n\n"
        "All 2016–2026 metrics are retrospective (examined repeatedly across prior generations). "
        "2025–2026 is NOT claimed as untouched out-of-sample data.\n\n"
        "## Original Survivor Universe (U0)\n```\n" + comparison[wf_cols].to_string(index=False) + "\n```\n\n"
        "## Date-Added Sensitivity (U1 — Partial Point-in-Time Survivor List)\n```\n"
        + (date_added_comp[["book", "funded_equity_events", "entries_per_week", "net_sharpe", "excess_sharpe", "session_cagr", "max_drawdown", "strict_pass"]].to_string(index=False) if not date_added_comp.empty else "(not run)")
        + "\n```\n",
        encoding="utf-8",
    )

    # DECISION.md
    disp_cols = [
        "book", "data_quality", "funded_equity_events", "entries_per_week", "etf_episodes",
        "net_sharpe", "excess_sharpe", "session_cagr", "max_drawdown", "annual_vol",
        "avg_physical_cash", "stress_1_5x_sr", "stress_2_0x_sr", "delay_1d_sr",
        "event_expectancy", "recent_2025_2026_sr", "strict_pass", "minimum_frequency_pass",
    ]
    dec_lines = [
        "# Event Alpha V10 — Final Decision Report",
        "",
        f"**Primary Verdict:** `{primary_verdict}`",
        "",
        f"- V9 Baseline Reconciliation: `{'PASS' if baseline_ok else 'FAIL'}`",
        f"- Full Historical Universe (`U2`): `{u_classes['U2']['status']}`",
        f"- SEC `companyfacts` Downloaded: `{sec_summary.get('companyfacts_ok', 0)}/{sec_summary.get('u0_ciks_requested', 0)}`",
        f"- Unique 10-K/10-Q/A Filings Processed (`2013–2026`): `{sec_summary.get('unique_filings', 0)}`",
        f"- Issuers Normalized: `{len(norm_cov)}`",
        "- **Retrospective Disclosure:** All 2016–2026 metrics are retrospective on a survivor equity universe (`U0`). Market OHLCV caches (`yfinance`) and Wikipedia constituent lists are classified `RESEARCH_ONLY`. MSU WRDS was excluded.",
        "",
        "## Frozen Candidate Matrix Comparison",
        "```",
        comparison[disp_cols].to_string(index=False),
        "```",
        "",
        "## Event Study Summary (Primary Horizons: S10=60, S11=40, S12=40)",
        "```",
        ev_study.loc[ev_study["is_primary"] == True].to_string(index=False) if ("is_primary" in ev_study.columns and (ev_study["is_primary"] == True).any()) else ev_study.to_string(index=False),
        "```",
        "",
        "## U1 Date-Added Sensitivity (Partial Point-in-Time)",
        "```",
        date_added_comp[["book", "net_sharpe", "excess_sharpe", "session_cagr", "max_drawdown", "entries_per_week", "strict_pass"]].to_string(index=False) if not date_added_comp.empty else "(empty)",
        "```",
        "",
        "Nothing was pushed, merged, deployed, or activated for live/shadow trading.",
        "",
    ]
    (report_dir / "DECISION.md").write_text("\n".join(dec_lines), encoding="utf-8")
    write_forward_validation_protocol(report_dir / "FORWARD_VALIDATION_PROTOCOL.md")
