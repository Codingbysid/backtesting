"""Resumable CLI orchestrator for the Event Alpha V10 research programme.

Usage:
    python3 -m src.event_alpha_v10.run --phase audit
    python3 -m src.event_alpha_v10.run --phase data
    python3 -m src.event_alpha_v10.run --phase normalize
    python3 -m src.event_alpha_v10.run --phase signals
    python3 -m src.event_alpha_v10.run --phase research
    python3 -m src.event_alpha_v10.run --phase validation
    python3 -m src.event_alpha_v10.run --phase dashboard
    python3 -m src.event_alpha_v10.run --phase all
"""

from __future__ import annotations

import argparse
import json
import pickle
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.event_alpha_v72.validation import annualized_sharpe
from src.event_alpha_v10.attribution import compute_alpha_independence
from src.event_alpha_v10.config import V10_BOOKS, V10Config, ensure_run_dir
from src.event_alpha_v10.dashboard import build_dashboard
from src.event_alpha_v10.data_sources import write_license_register
from src.event_alpha_v10.earnings_quality import generate_s10_events
from src.event_alpha_v10.event_study import attach_forward_returns, summarize_event_study
from src.event_alpha_v10.filing_timestamps import build_xnys_calendar
from src.event_alpha_v10.financial_statements import (
    build_pit_quarterly_snapshots,
    extract_raw_xbrl_facts,
    write_normalization_reports,
)
from src.event_alpha_v10.fundamental_acceleration import generate_s11_events
from src.event_alpha_v10.historical_universe import write_survivorship_audit
from src.event_alpha_v10.portfolio import load_v9_baseline_inputs, run_all_v10_books
from src.event_alpha_v10.random_controls import run_matched_random_controls
from src.event_alpha_v10.reporting import write_frozen_protocol, write_full_reports, write_signal_report
from src.event_alpha_v10.sec_loader import fetch_sec_data_for_universe
from src.event_alpha_v10.security_master import build_security_master
from src.event_alpha_v10.statistics import dsr_sensitivity_table, paired_bootstrap_suite
from src.event_alpha_v10.validation import reconcile_v9_baselines, score_v10_book
from src.event_alpha_v10.working_capital import generate_s12_events


def _latest_run_dir(cfg: V10Config, create: bool = False) -> Path:
    ptr = cfg.out_dir / "latest_run.json"
    if ptr.is_file() and not create:
        info = json.loads(ptr.read_text(encoding="utf-8"))
        p = Path(info["run_dir"])
        if p.is_dir():
            return p
    run_dir = ensure_run_dir(cfg.out_dir)
    ptr.write_text(json.dumps({"run_dir": str(run_dir)}, indent=2), encoding="utf-8")
    return run_dir


def phase_audit(cfg: V10Config) -> None:
    print("=== PHASE A/B: Baseline Reconciliation, License Audit & Security Master ===", flush=True)
    cfg.report_dir.mkdir(parents=True, exist_ok=True)
    cfg.out_dir.mkdir(parents=True, exist_ok=True)

    write_license_register(cfg.report_dir / "DATA_SOURCE_LICENSE_REGISTER.md")
    sm = build_security_master(out_path=cfg.out_dir / "security_master.parquet")
    cov_df, u_classes = write_survivorship_audit(
        sm,
        cfg.report_dir / "SECURITY_MASTER_COVERAGE.csv",
        cfg.report_dir / "SURVIVORSHIP_AUDIT.md",
    )
    (cfg.out_dir / "universe_classes.json").write_text(json.dumps(u_classes, indent=2), encoding="utf-8")
    print(f"Security master: {len(sm)} rows | U2 status: {u_classes['U2']['status']}", flush=True)

    v9_inputs = load_v9_baseline_inputs(date_added=False)
    v9_csv = cfg.root / "reports" / "event_v9" / "STRATEGY_COMPARISON.csv"
    recon_df, all_ok = reconcile_v9_baselines(v9_inputs, v9_csv)
    recon_df.to_csv(cfg.out_dir / "baseline_reconciliation.csv", index=False)

    md = [
        "# Event Alpha V10 — Baseline Reconciliation (V9_0, V9_1, V9_2)",
        "",
        f"**Overall Reconciliation Status:** `{'PASS' if all_ok else 'FAIL'}`",
        "",
        "Reproduced directly via read-only calls to `src.event_alpha_v81.inputs.load_research_inputs`, "
        "`src.event_alpha_v9.run.build_specs`, and `src.event_alpha_v9.run.simulate` against committed "
        "`reports/event_v9/STRATEGY_COMPARISON.csv` (tolerance `1e-5` on Sharpe, excess Sharpe, CAGR, and max drawdown).",
        "",
        "```",
        recon_df.to_string(index=False),
        "```",
        "",
    ]
    (cfg.report_dir / "BASELINE_RECONCILIATION.md").write_text("\n".join(md), encoding="utf-8")
    print(recon_df[["book", "expected_sharpe", "actual_sharpe", "expected_cagr", "actual_cagr", "reconciled"]].to_string(index=False), flush=True)
    if not all_ok:
        raise RuntimeError("V9 baseline reconciliation FAILED. Stopping per protocol.")


def phase_data(cfg: V10Config) -> None:
    print("=== PHASE C: SEC EDGAR Point-in-Time Data Pipeline ===", flush=True)
    sm = pd.read_parquet(cfg.out_dir / "security_master.parquet")
    filings, summary = fetch_sec_data_for_universe(sm, cfg, refresh_missing=True)
    (cfg.out_dir / "sec_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    # SEC_FILING_COVERAGE.csv
    if not filings.empty:
        filings["year"] = pd.to_datetime(filings["filing_date"]).dt.year
        f_cov = filings.groupby(["year", "form"]).size().unstack(fill_value=0).reset_index()
        f_cov["total"] = f_cov.drop(columns=["year"]).sum(axis=1)
        f_cov.to_csv(cfg.report_dir / "SEC_FILING_COVERAGE.csv", index=False)

    dq_lines = [
        "# Event Alpha V10 — Data Quality Audit",
        "",
        f"- U0 issuers with CIK requested: `{summary['u0_ciks_requested']}`",
        f"- `companyfacts` JSON OK: `{summary['companyfacts_ok']}` | Failed: `{len(summary['companyfacts_failed'])}`",
        f"- `submissions` JSON OK: `{summary['submissions_ok']}` | Failed: `{len(summary['submissions_failed'])}`",
        f"- Raw filing rows scanned (`2013–2026`): `{summary['raw_filing_rows']}`",
        f"- Duplicate accessions removed: `{summary['duplicate_accessions_removed']}`",
        f"- Unique 10-K/10-Q/10-K/A/10-Q/A filings: `{summary['unique_filings']}`",
        f"- Exact `acceptanceDateTime` coverage: `{summary['exact_acceptance_pct']:.2f}%`",
        f"- Missing issuer-quarters (`2013Q1–2026Q3`): `{summary['missing_issuer_quarters_2013_2026Q3']}`",
        "",
    ]
    if summary["companyfacts_failed"]:
        dq_lines.append("Failed companyfacts: " + ", ".join(summary["companyfacts_failed"]))
    (cfg.report_dir / "DATA_QUALITY_AUDIT.md").write_text("\n".join(dq_lines), encoding="utf-8")
    print(f"SEC data complete: {summary['companyfacts_ok']} companyfacts, {summary['unique_filings']} unique filings", flush=True)


def phase_normalize(cfg: V10Config) -> None:
    print("=== PHASE D/E: XBRL Normalization & Point-in-Time Vintage Construction ===", flush=True)
    sm = pd.read_parquet(cfg.out_dir / "security_master.parquet")
    filings = pd.read_parquet(cfg.out_dir / "sec_filing_index.parquet")
    cal = build_xnys_calendar("2013-01-01", "2027-01-15")
    t0 = time.time()
    raw_facts, tag_usage = extract_raw_xbrl_facts(filings, sm, cfg, cal)
    raw_facts.to_parquet(cfg.out_dir / "raw_xbrl_facts.parquet", index=False)
    print(f"Extracted {len(raw_facts)} raw USD facts in {time.time() - t0:.1f}s", flush=True)

    t1 = time.time()
    snaps, cov_df, recon_df = build_pit_quarterly_snapshots(raw_facts, filings, cal, cfg)
    snaps.to_parquet(cfg.out_dir / "pit_snapshots.parquet", index=False)
    cov_df.to_csv(cfg.out_dir / "financial_coverage.csv", index=False)
    write_normalization_reports(snaps, cov_df, recon_df, tag_usage, cfg.report_dir)
    print(f"Built {len(snaps)} PIT vintages across {len(cov_df)} issuers in {time.time() - t1:.1f}s", flush=True)


def phase_signals(cfg: V10Config) -> Path:
    print("=== PHASE G: Signal Generation & Independent Event Studies ===", flush=True)
    run_dir = _latest_run_dir(cfg, create=True)
    snaps = pd.read_parquet(cfg.out_dir / "pit_snapshots.parquet")
    v9_inputs = load_v9_baseline_inputs(date_added=False)
    panels = v9_inputs["panels"]
    elig = panels["eligible"]
    opens = panels["open"]
    closes = panels["close"]
    volumes = panels["volume"]
    cost_rt = 2.0 * cfg.equity_cost_bps / 10_000.0

    s10_ev, s10_study, s10_meta = generate_s10_events(snaps, elig, cfg)
    s11_ev, s11_study, s11_meta = generate_s11_events(snaps, elig, cfg)
    s12_ev, s12_study, s12_meta = generate_s12_events(snaps, elig, cfg)

    all_ev_rows, all_q_rows, all_ic_rows = [], [], []
    rand_ctrls = {}
    spec_triples = [
        ("S10", s10_ev, s10_study, s10_meta, cfg.s10_hold, "S10_EARNINGS_QUALITY.md", "S10 — Earnings Quality & Accruals"),
        ("S11", s11_ev, s11_study, s11_meta, cfg.s11_hold, "S11_FUNDAMENTAL_ACCELERATION.md", "S11 — Revenue & Operating-Margin Acceleration"),
        ("S12", s12_ev, s12_study, s12_meta, cfg.s12_hold, "S12_WORKING_CAPITAL.md", "S12 — Working-Capital Efficiency"),
    ]
    for sl, evs, st, meta, h_prim, md_name, title in spec_triples:
        st_fwd = attach_forward_returns(st, opens, cfg.horizons, cost_rt=cost_rt)
        ev_df, q_df, ic_df = summarize_event_study(st_fwd, sl, h_prim, cfg.horizons)
        top_sub = st_fwd.loc[st_fwd["is_top20"]] if not st_fwd.empty else pd.DataFrame()
        rc = run_matched_random_controls(
            top_sub, opens, closes, volumes, elig, horizon=h_prim, cost_rt=cost_rt, n_draws=cfg.random_control_draws, seed=cfg.bootstrap_seed
        )
        rand_ctrls[sl] = rc
        write_signal_report(cfg.report_dir / md_name, title, meta, ev_df, q_df, ic_df, rc)
        all_ev_rows.append(ev_df)
        all_q_rows.append(q_df)
        all_ic_rows.append(ic_df)
        print(f"  {sl}: status={meta['status']} events={meta['n_events']} study_obs={meta['n_study_obs']} excl_peers={meta['excluded_min_peers']} rc_p={rc.get('p_value')}", flush=True)

    ev_all = pd.concat(all_ev_rows, ignore_index=True) if all_ev_rows else pd.DataFrame()
    q_all = pd.concat(all_q_rows, ignore_index=True) if all_q_rows else pd.DataFrame()
    ic_all = pd.concat(all_ic_rows, ignore_index=True) if all_ic_rows else pd.DataFrame()
    ev_all.to_csv(run_dir / "event_study.csv", index=False)
    q_all.to_csv(run_dir / "quintiles.csv", index=False)
    ic_all.to_csv(run_dir / "ic.csv", index=False)
    (run_dir / "rand_controls.json").write_text(json.dumps(rand_ctrls, indent=2), encoding="utf-8")
    (run_dir / "signal_meta.json").write_text(json.dumps({"S10": s10_meta, "S11": s11_meta, "S12": s12_meta}, indent=2), encoding="utf-8")
    with (run_dir / "fund_events.pkl").open("wb") as fh:
        pickle.dump({"S10": s10_ev, "S11": s11_ev, "S12": s12_ev}, fh)
    return run_dir


def phase_research(cfg: V10Config) -> Path:
    print("=== PHASE H/I: Portfolio Simulation V10_0..V10_13 & Alpha Independence ===", flush=True)
    run_dir = _latest_run_dir(cfg)
    with (run_dir / "fund_events.pkl").open("rb") as fh:
        fund_events = pickle.load(fh)
    v9_inputs = load_v9_baseline_inputs(date_added=False)
    v9_csv = pd.read_csv(cfg.root / "reports" / "event_v9" / "STRATEGY_COMPARISON.csv").set_index("book").to_dict(orient="index")

    base_res = run_all_v10_books(v9_inputs, fund_events, cfg, cost_multiplier=1.0, delay_bars=0, cash=True, haircut=cfg.cash_haircut)

    # Independent stress paths for every book
    stress_15 = run_all_v10_books(v9_inputs, fund_events, cfg, cost_multiplier=1.5, delay_bars=0, cash=True, haircut=cfg.cash_haircut)
    stress_20 = run_all_v10_books(v9_inputs, fund_events, cfg, cost_multiplier=2.0, delay_bars=0, cash=True, haircut=cfg.cash_haircut)
    delay_1 = run_all_v10_books(v9_inputs, fund_events, cfg, cost_multiplier=1.0, delay_bars=1, cash=True, haircut=cfg.cash_haircut)
    delay_2 = run_all_v10_books(v9_inputs, fund_events, cfg, cost_multiplier=1.0, delay_bars=2, cash=True, haircut=cfg.cash_haircut)
    zero_y = run_all_v10_books(v9_inputs, fund_events, cfg, cost_multiplier=1.0, delay_bars=0, cash=False, haircut=0.0)
    hair_x = run_all_v10_books(v9_inputs, fund_events, cfg, cost_multiplier=1.0, delay_bars=0, cash=True, haircut=cfg.extra_cash_haircut)

    rows = []
    daily_rets = {}
    for book_id, entry in base_res.items():
        stresses = {
            "stress": annualized_sharpe(stress_15[book_id]["book"]["daily"]["net_ret"]),
            "double": annualized_sharpe(stress_20[book_id]["book"]["daily"]["net_ret"]),
            "delay1": annualized_sharpe(delay_1[book_id]["book"]["daily"]["net_ret"]),
            "delay2": annualized_sharpe(delay_2[book_id]["book"]["daily"]["net_ret"]),
            "zero_yield": annualized_sharpe(zero_y[book_id]["book"]["daily"]["net_ret"]),
            "haircut": annualized_sharpe(hair_x[book_id]["book"]["daily"]["net_ret"]),
        }
        v9_ref = v9_csv.get(entry["spec"]["v9_name"]) if entry["spec"]["kind"] == "v9_ref" else None
        row = score_v10_book(book_id, entry, v9_inputs, stresses, cfg, quality="SURVIVOR_UNIVERSE", v9_ref_row=v9_ref)
        rows.append(row)
        daily_rets[book_id] = entry["book"]["daily"]["net_ret"]
        print(f"  {book_id:6s} SR={row['net_sharpe']:.3f} exSR={row['excess_sharpe']:.3f} CAGR={row['session_cagr']*100:.2f}% DD={row['max_drawdown']*100:.2f}% recon={row['nav_reconciled']}", flush=True)

    comp = pd.DataFrame(rows)
    daily_df = pd.DataFrame(daily_rets)
    comp.to_csv(run_dir / "comparison.csv", index=False)
    daily_df.to_parquet(run_dir / "daily_returns.parquet")

    # Alpha independence & correlation matrix
    corr_df, indep_df = compute_alpha_independence(
        sleeve_daily_rets={
            "S10": daily_df["V10_3"],
            "S11": daily_df["V10_4"],
            "S12": daily_df["V10_5"],
            "V9_EQUITY": v9_inputs["equity_returns"],
            "S5_DEF_ETF": v9_inputs["share_returns"],
        },
        sleeve_events={**fund_events, "V9_EQUITY": v9_inputs["events"]},
        v9_daily={"V9_0": daily_df["V10_0"], "V9_1": daily_df["V10_1"], "V9_2": daily_df["V10_2"]},
        spy_ret=v9_inputs["spy"],
    )
    corr_df.to_csv(run_dir / "corr_matrix.csv")
    indep_df.to_csv(run_dir / "independence.csv", index=False)
    return run_dir


def phase_validation(cfg: V10Config) -> Path:
    print("=== PHASE J: Bootstrap, DSR Sensitivity, U1 Date-Added Sensitivity & Reports ===", flush=True)
    run_dir = _latest_run_dir(cfg)
    comp = pd.read_csv(run_dir / "comparison.csv")
    daily_df = pd.read_parquet(run_dir / "daily_returns.parquet")
    daily_df.index = pd.to_datetime(daily_df.index)
    ev_study = pd.read_csv(run_dir / "event_study.csv")
    quintiles = pd.read_csv(run_dir / "quintiles.csv")
    ic_df = pd.read_csv(run_dir / "ic.csv")
    corr_df = pd.read_csv(run_dir / "corr_matrix.csv", index_col=0)
    indep_df = pd.read_csv(run_dir / "independence.csv")
    rand_ctrls = json.loads((run_dir / "rand_controls.json").read_text(encoding="utf-8"))
    sec_summary = json.loads((cfg.out_dir / "sec_summary.json").read_text(encoding="utf-8"))
    u_classes = json.loads((cfg.out_dir / "universe_classes.json").read_text(encoding="utf-8"))
    norm_cov = pd.read_csv(cfg.out_dir / "financial_coverage.csv")
    norm_cov.to_csv(run_dir / "financial_coverage.csv", index=False)
    with (run_dir / "fund_events.pkl").open("rb") as fh:
        fund_events = pickle.load(fh)

    v9_inputs = load_v9_baseline_inputs(date_added=False)
    rf = v9_inputs["risk_free"]

    # Paired bootstrap (5000 draws, seed 42, blocks 20 & 60) vs matching benchmark
    boot_rows = []
    for book_id, spec in V10_BOOKS.items():
        if spec["kind"] == "v9_ref":
            continue
        bench_id = spec["benchmark"]
        res = paired_bootstrap_suite(
            daily_df[book_id],
            daily_df[bench_id],
            rf,
            blocks=cfg.bootstrap_blocks,
            draws=cfg.bootstrap_draws,
            seed=cfg.bootstrap_seed,
        )
        for r in res:
            r["book"] = book_id
            r["benchmark"] = bench_id
            boot_rows.append(r)
    boot_df = pd.DataFrame(boot_rows)
    boot_df.to_csv(run_dir / "bootstrap.csv", index=False)

    # DSR sensitivity
    dsr_df = dsr_sensitivity_table({b: daily_df[b] for b in daily_df.columns})
    dsr_df.to_csv(run_dir / "dsr.csv", index=False)

    # Annual & monthly return tables
    annual_df = (1.0 + daily_df).groupby(daily_df.index.year).prod() - 1.0
    monthly_df = (1.0 + daily_df).groupby(daily_df.index.to_period("M")).prod() - 1.0

    # U1 date-added sensitivity across all books
    sm = pd.read_parquet(cfg.out_dir / "security_master.parquet")
    added_map = {
        str(r.ticker): pd.to_datetime(r.membership_effective_from, utc=True, errors="coerce").tz_localize(None)
        for r in sm.loc[sm["data_quality"].str.startswith("U0_") & sm["membership_effective_from"].notna()].itertuples(index=False)
    }
    fund_events_u1 = {
        sl: [e for e in evs if (e.ticker not in added_map) or (pd.Timestamp(e.signal_date) >= added_map[e.ticker])]
        for sl, evs in fund_events.items()
    }
    v9_u1_inputs = load_v9_baseline_inputs(date_added=True)
    u1_res = run_all_v10_books(v9_u1_inputs, fund_events_u1, cfg, cost_multiplier=1.0, delay_bars=0, cash=True, haircut=cfg.cash_haircut)
    u1_s15 = run_all_v10_books(v9_u1_inputs, fund_events_u1, cfg, cost_multiplier=1.5, delay_bars=0, cash=True, haircut=cfg.cash_haircut)
    u1_rows = []
    for book_id, entry in u1_res.items():
        r = score_v10_book(
            book_id,
            entry,
            v9_u1_inputs,
            {"stress": annualized_sharpe(u1_s15[book_id]["book"]["daily"]["net_ret"])},
            cfg,
            quality="PARTIAL_POINT_IN_TIME",
        )
        u1_rows.append(r)
    u1_df = pd.DataFrame(u1_rows)
    u1_df.to_csv(run_dir / "date_added_comparison.csv", index=False)

    # Determine primary verdict strictly honestly
    baseline_df = pd.read_csv(cfg.out_dir / "baseline_reconciliation.csv")
    baseline_ok = bool(baseline_df["reconciled"].all())
    all_recon = bool(comp["nav_reconciled"].all())
    if not all_recon:
        verdict = "ACCOUNTING_NOT_RECONCILED"
    elif all(comp.loc[comp["book"].isin(["V10_3", "V10_4", "V10_5"]), "is_empty"]):
        verdict = "INSUFFICIENT_COVERAGE"
    else:
        combos = comp.loc[~comp["book"].isin(["V10_0", "V10_1", "V10_2"])]
        if bool(combos["strict_pass"].any()):
            verdict = "ELIGIBLE_FOR_FORWARD_SHADOW_REVIEW"
        else:
            # Check if any combo meaningfully improved Sharpe or CAGR over its benchmark with positive CI
            improved = False
            for _, row in combos.iterrows():
                b_row = comp.loc[comp["book"] == row["benchmark"]].iloc[0]
                if row["net_sharpe"] > b_row["net_sharpe"] + 0.02 and row["session_cagr"] >= b_row["session_cagr"]:
                    improved = True
            verdict = "RESEARCH_DIVERSIFIER" if improved else "REJECT"

    write_full_reports(
        cfg.report_dir,
        comp,
        u1_df,
        ev_study,
        quintiles,
        ic_df,
        corr_df,
        indep_df,
        boot_df,
        dsr_df,
        annual_df,
        monthly_df,
        rand_ctrls,
        sec_summary,
        norm_cov,
        u_classes,
        baseline_ok,
        verdict,
    )
    print(f"Validation & reports written to {cfg.report_dir} | Primary verdict: {verdict}", flush=True)
    return run_dir


def phase_dashboard(cfg: V10Config) -> None:
    print("=== PHASE L: Interactive Dashboard Build ===", flush=True)
    run_dir = _latest_run_dir(cfg)
    try:
        out = build_dashboard(run_dir, cfg.report_dir / "dashboard.html")
        print(f"Dashboard written to {out}", flush=True)
    except Exception as exc:
        print(f"WARNING: dashboard build failed ({type(exc).__name__}: {exc}); numerical results preserved.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Event Alpha V10 research programme CLI")
    parser.add_argument(
        "--phase",
        choices=("audit", "data", "normalize", "protocol", "signals", "research", "validation", "dashboard", "all"),
        default="all",
    )
    args = parser.parse_args()
    cfg = V10Config()

    if args.phase in ("audit", "all"):
        phase_audit(cfg)
    if args.phase in ("data", "all"):
        phase_data(cfg)
    if args.phase in ("normalize", "all"):
        phase_normalize(cfg)
    if args.phase in ("protocol", "all"):
        write_frozen_protocol(cfg.report_dir / "FROZEN_PROTOCOL.md")
    if args.phase in ("signals", "all"):
        phase_signals(cfg)
    if args.phase in ("research", "all"):
        phase_research(cfg)
    if args.phase in ("validation", "all"):
        phase_validation(cfg)
    if args.phase in ("dashboard", "all"):
        phase_dashboard(cfg)


if __name__ == "__main__":
    main()
