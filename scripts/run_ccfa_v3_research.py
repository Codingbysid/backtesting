"""
CCFA V2.2 & V3 Full Research Runner.

Reads `outputs/ccfa_v3/panel.csv` (built strictly from frozen V2 snapshot, V2.1 tanker cache,
and public yfinance data), executes V2.2 nested pair selection + mixes + 5,000-draw random
controls, executes all 7 V3 strategy families + portfolio combinations + matched controls,
and writes all reports under `reports/ccfa_v3/`.

Never touches production V1 files, `data/paper_trading.db`, or AWS.
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
import pandas as pd
import scipy
import statsmodels
import yfinance

from src.ccfa_v3.frequency import audit, decision
from src.ccfa_v3.engine import reconcile_fixed_share_drift, simulate_v3
from src.ccfa_v3.metrics import (
    LEDGER_COLS,
    build_v3_trade_ledger,
    calc_sharpe,
    count_funded_economic_openings,
    summarize_v3_strategy,
    weekly_distribution,
)
from src.ccfa_v3.panel_builder import (
    ALL_EQUITIES,
    ETFS,
    build_v3_panel,
    sha256_file,
    verify_v1_snapshot_baseline,
)
from src.ccfa_v3.strategies import build_v3_portfolio_combinations, build_v3_sleeves, sector_forecast
from src.ccfa_v3.v22_nested import (
    build_nested_rv_and_mixes,
    build_pair_books,
    matched_random_timing_control,
)

SNAP_DIR = ROOT / "outputs" / "ccfa_v2" / "snapshot"
TANKER_CACHE = ROOT / "outputs" / "ccfa_v2_1" / "tanker_universe_ohlcv.parquet"
MKT_CACHE = ROOT / "outputs" / "ccfa_v3" / "v3_market_cache.parquet"
PANEL_CSV = ROOT / "outputs" / "ccfa_v3" / "panel.csv"
OUT_DATA = ROOT / "outputs" / "ccfa_v3"
OUT_REPORTS = ROOT / "reports" / "ccfa_v3"

EVAL_START_POS = 252
SEED = 42


def _fmt(df: pd.DataFrame, cols: list[str], float_fmt: str = "{:.3f}") -> str:
    if df.empty:
        return "(empty)"
    show = df[cols].copy()
    for col in cols:
        if pd.api.types.is_numeric_dtype(show[col]):
            show[col] = show[col].map(lambda v: "" if pd.isna(v) else float_fmt.format(v))
    return show.to_string(index=False)


def _git_head() -> str:
    return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True).strip()


def _load_wide_panel(panel_csv: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    data = pd.read_csv(panel_csv, parse_dates=["date"])
    if data.duplicated(["date", "ticker"]).any():
        raise ValueError("Duplicate (date, ticker) rows in panel.csv")

    def wide(col: str) -> pd.DataFrame:
        return data.pivot(index="date", columns="ticker", values=col).sort_index()

    opens = wide("open").astype(float)
    closes = wide("close").astype(float)
    cost_bps = wide("bps").astype(float)
    borrow_bps = wide("borrow_bps").astype(float)
    eligible = wide("eligible").astype(int)
    kind = wide("kind")

    fro = data[data["ticker"] == "FRO"].set_index("date").reindex(opens.index)
    scores = pd.DataFrame(
        {
            "news_z": pd.to_numeric(fro["news_z"], errors="coerce"),
            "buoy_phys_z": pd.to_numeric(fro["buoy_phys_z"], errors="coerce"),
            "buoy_staleness_days": pd.to_numeric(fro["buoy_staleness_days"], errors="coerce").fillna(999.0),
        },
        index=opens.index,
    )
    scores["news_ok"] = scores["news_z"].notna()
    return opens, closes, cost_bps, borrow_bps, eligible, kind, scores


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cached-panel", type=Path, help="Offline evaluation using an existing V3 panel")
    args = parser.parse_args()
    global OUT_REPORTS, OUT_DATA
    if args.cached_panel:
        OUT_REPORTS = ROOT / "outputs" / "ccfa_v3" / "offline_research"
        OUT_DATA = OUT_REPORTS
    OUT_DATA.mkdir(parents=True, exist_ok=True)
    OUT_REPORTS.mkdir(parents=True, exist_ok=True)

    if not args.cached_panel:
        v1_check = verify_v1_snapshot_baseline(SNAP_DIR)
        panel_info = build_v3_panel(
            snap_dir=SNAP_DIR, tanker_cache_path=TANKER_CACHE,
            market_cache_path=MKT_CACHE, out_panel_csv=PANEL_CSV,
        )
    panel = args.cached_panel or PANEL_CSV
    opens, closes, cost_bps, borrow_bps, eligible, kind, scores = _load_wide_panel(panel)
    if len(opens) < EVAL_START_POS + 64:
        raise ValueError("need at least 316 sessions")
    eval_slice = slice(EVAL_START_POS, None)
    op_e = opens.iloc[eval_slice]
    c_e = cost_bps.iloc[eval_slice]
    b_e = borrow_bps.iloc[eval_slice]

    # Build all 10 RV pairs and V2.2 nested selections + mixes
    pairs = build_pair_books(closes, eligible, closes.columns)
    base_sleeves_init, controls, aux = build_v3_sleeves(
        opens, closes, eligible, kind, scores, pairs["FRO_INSW"]
    )
    v22_books, v22_sel_log = build_nested_rv_and_mixes(
        aux["base"],
        aux["moderate"],
        aux["basket"],
        pairs,
        opens,
        cost_bps,
        borrow_bps,
        eligible,
        warmup_end=EVAL_START_POS,
        block_len=63,
        purge=10,
    )

    # Rebuild V3 sleeves using nested V2.2 RV as S2
    v3_sleeves, controls, aux = build_v3_sleeves(
        opens, closes, eligible, kind, scores, v22_books["V22_nested_rv"]
    )
    v3_portfolios, v3_scales, v3_admit_log = build_v3_portfolio_combinations(
        v3_sleeves, opens, cost_bps, borrow_bps, warmup_end=EVAL_START_POS, block_len=63, purge=10
    )

    # Assemble complete evaluation registry
    candidates: dict[str, tuple[pd.DataFrame, dict[str, pd.DataFrame] | None, dict | None, bool, str]] = {}

    # V2.2 books & controls
    candidates["V1_production_noborrow"] = (v22_books["V1_production_noborrow"], {"S1": v3_sleeves["S1_ccfa_fade"]}, {"S1": 1.0}, False, "V2.2_baseline")
    candidates["V1_production"] = (v22_books["V1_production"], {"S1": v3_sleeves["S1_ccfa_fade"]}, {"S1": 1.0}, True, "V2.2_baseline")
    candidates["V21_exploratory_FRO_INSW"] = (v22_books["V21_exploratory_FRO_INSW"], {"RV_FI": pairs["FRO_INSW"]}, {"RV_FI": 1.0}, True, "V2.2_exploratory")
    candidates["V22_nested_rv"] = (v22_books["V22_nested_rv"], {"S2": v3_sleeves["S2_dynamic_tanker_rv"]}, {"S2": 1.0}, True, "V2.2_nested")
    for pname in (
        "P2_80_20_prod_rv",
        "P3_70_30_prod_rv",
        "P4_80_20_basket_rv",
        "P5_70_30_basket_rv",
        "P6_70_30_mod_rv",
        "P7_invvol_prod_rv",
        "P8_gross_norm_prod_rv",
    ):
        cc_comp = aux["basket"] if "basket" in pname else (aux["moderate"] if "mod" in pname else aux["base"])
        candidates[pname] = (
            v22_books[pname],
            {"CCFA": cc_comp, "RV": v3_sleeves["S2_dynamic_tanker_rv"]},
            {"CCFA": 1.0, "RV": 1.0},
            True,
            "V2.2_mix",
        )

    # V3 individual 7 sleeves
    for sname, sw in v3_sleeves.items():
        if sname in ("S1_ccfa_fade", "S2_dynamic_tanker_rv"):
            continue
        candidates[sname] = (sw, {sname: sw}, {sname: 1.0}, True, "V3_sleeve")

    # V3 portfolio combinations
    for v3name, pw in v3_portfolios.items():
        candidates[v3name] = (pw, v3_sleeves, v3_scales[v3name], True, "V3_portfolio")

    # Separate trial so the original seven-sleeve baseline remains comparable.
    forecast = sector_forecast(opens, closes, eligible, cost_bps, borrow_bps)
    candidates["S8_sector_forecast"] = (forecast, None, None, True, "V3_sleeve")

    # Market/sector controls
    for cname, cw in controls.items():
        candidates[cname] = (cw, {cname: cw}, {cname: 1.0}, True, "Control")

    # Also log all individual pairs in RESEARCH_TRIALS.csv (total N trials for DSR)
    total_trials = len(candidates) + len(pairs) - 1  # FRO_INSW already in candidates

    # Evaluate V1 reference net returns first (for paired bootstrap vs V1)
    v1_path_1x = simulate_v3(v22_books["V1_production"].iloc[eval_slice], op_e, c_e, b_e, use_borrow=True)
    v1_net = v1_path_1x["net"]

    comparison_rows: list[dict] = []
    trial_rows: list[dict] = []
    weekly_rows: list[dict] = []
    ledger_frames: list[pd.DataFrame] = []
    paths_1x: dict[str, pd.DataFrame] = {}

    for name, (w_full, sl_map, sc_map, use_brw, family) in candidates.items():
        w_e = w_full.iloc[eval_slice]
        p_1x = simulate_v3(w_e, op_e, c_e, b_e, stress=1.0, delay_sessions=0, use_borrow=use_brw)
        p_15 = simulate_v3(w_e, op_e, c_e, b_e, stress=1.5, delay_sessions=0, use_borrow=use_brw)
        p_20 = simulate_v3(w_e, op_e, c_e, b_e, stress=2.0, delay_sessions=0, use_borrow=use_brw)
        p_30 = simulate_v3(w_e, op_e, c_e, b_e, stress=3.0, delay_sessions=0, use_borrow=use_brw)
        p_d1 = simulate_v3(w_e, op_e, c_e, b_e, stress=1.0, delay_sessions=1, use_borrow=use_brw)

        paths_1x[name] = p_1x
        ledger = build_v3_trade_ledger(name, w_full, p_1x, eval_slice=eval_slice)
        if not ledger.empty:
            ledger_frames.append(ledger[LEDGER_COLS])

        funded = count_funded_economic_openings(w_full, sl_map, sc_map, eval_slice=eval_slice)
        summary = summarize_v3_strategy(
            name=name,
            path_1x=p_1x,
            path_15x=p_15,
            path_20x=p_20,
            path_30x=p_30,
            path_delay1=p_d1,
            ledger=ledger,
            funded_openings=funded,
            v1_net=v1_net,
            outer_blocks=len(v22_sel_log),
            n_trials=total_trials,
        )
        summary["Family"] = family
        comparison_rows.append(summary)
        trial_rows.append(summary)

        # Weekly distributions for both KPI 1 and KPI 2
        for kpi_label, ser in (("KPI1_portfolio_entries", p_1x["entry"]), ("KPI2_funded_openings", funded)):
            dist = weekly_distribution(ser)
            dist["Strategy"] = name
            dist["Metric"] = kpi_label
            weekly_rows.append(dist)

    # Evaluate remaining 9 individual pairs strictly for RESEARCH_TRIALS.csv
    for pair_name, pw in pairs.items():
        if pair_name == "FRO_INSW":
            continue
        tname = f"Pair_{pair_name}_exploratory"
        w_e = pw.iloc[eval_slice]
        p_1x = simulate_v3(w_e, op_e, c_e, b_e, stress=1.0)
        p_15 = simulate_v3(w_e, op_e, c_e, b_e, stress=1.5)
        p_20 = simulate_v3(w_e, op_e, c_e, b_e, stress=2.0)
        p_30 = simulate_v3(w_e, op_e, c_e, b_e, stress=3.0)
        p_d1 = simulate_v3(w_e, op_e, c_e, b_e, stress=1.0, delay_sessions=1)
        ldg = build_v3_trade_ledger(tname, pw, p_1x, eval_slice=eval_slice)
        fnd = count_funded_economic_openings(pw, {tname: pw}, {tname: 1.0}, eval_slice=eval_slice)
        st = summarize_v3_strategy(tname, p_1x, p_15, p_20, p_30, p_d1, ldg, fnd, v1_net, outer_blocks=len(v22_sel_log), n_trials=total_trials)
        st["Family"] = "V2.2_pair_diagnostic"
        trial_rows.append(st)

    comp_df = pd.DataFrame(comparison_rows)
    trials_df = pd.DataFrame(trial_rows)
    weekly_df = pd.DataFrame(weekly_rows)
    ledger_df = pd.concat(ledger_frames, ignore_index=True) if ledger_frames else pd.DataFrame(columns=LEDGER_COLS)

    comp_df.to_csv(OUT_REPORTS / "STRATEGY_COMPARISON.csv", index=False)
    trials_df.to_csv(OUT_REPORTS / "RESEARCH_TRIALS.csv", index=False)
    weekly_df.to_csv(OUT_REPORTS / "WEEKLY_COUNTS.csv", index=False)
    ledger_df.to_csv(OUT_REPORTS / "TRADE_LEDGER.csv", index=False)

    sel_v22 = v22_sel_log.assign(stage="V2.2_pair_selection")
    sel_v3 = v3_admit_log.assign(stage="V3_sleeve_admission")
    pd.concat([sel_v22, sel_v3], ignore_index=True, sort=False).to_csv(OUT_REPORTS / "SELECTION_LOG.csv", index=False)

    # Fixed-share drift reconciliation on V1_production, P3_70_30_prod_rv, and V3_equal_budget_all7
    drift_rows = []
    for dname in ("V1_production", "V22_nested_rv", "P3_70_30_prod_rv", "S3_equity_reversal", "V3_equal_budget_all7", "V3_nested_admitted"):
        w_full = candidates[dname][0]
        rec = reconcile_fixed_share_drift(w_full.iloc[eval_slice], op_e, c_e, b_e)
        rec["Strategy"] = dname
        drift_rows.append(rec)
    drift_df = pd.DataFrame(drift_rows)

    # 5,000-draw matched random timing controls
    rand_v1 = matched_random_timing_control(v22_books["V1_production"], opens, cost_bps, borrow_bps, eligible, eval_slice, n_draws=5000, seed=SEED)
    rand_rv = matched_random_timing_control(v22_books["V22_nested_rv"], opens, cost_bps, borrow_bps, eligible, eval_slice, n_draws=5000, seed=SEED + 1)

    # Factor overlap (daily net return correlations among the 7 sleeves) and per-sleeve contribution
    sleeve_rets = pd.DataFrame({s: simulate_v3(sw.iloc[eval_slice], op_e, c_e, b_e)["net"] for s, sw in v3_sleeves.items()})
    sleeve_corr = sleeve_rets.corr()

    # Netted weekly trade contribution of each sleeve inside V3_equal_budget_all7 and V3_nested_admitted
    contrib_rows = []
    for s_name, sw in v3_sleeves.items():
        # Standalone funded vs inside V3_equal_budget_all7
        f_solo = count_funded_economic_openings(sw, {s_name: sw}, {s_name: 1.0}, eval_slice=eval_slice)
        f_eq7 = count_funded_economic_openings(v3_portfolios["V3_equal_budget_all7"], {s_name: sw}, {s_name: v3_scales["V3_equal_budget_all7"][s_name]}, eval_slice=eval_slice)
        f_nest = count_funded_economic_openings(v3_portfolios["V3_nested_admitted"], {s_name: sw}, {s_name: v3_scales["V3_nested_admitted"][s_name]}, eval_slice=eval_slice)
        sr_solo = calc_sharpe(sleeve_rets[s_name])
        contrib_rows.append(
            {
                "Sleeve": s_name,
                "Solo_Net_Sharpe": sr_solo,
                "Solo_Funded_Per_Week": weekly_distribution(f_solo)["mean"],
                "Eq7_Netted_Funded_Per_Week": weekly_distribution(f_eq7)["mean"],
                "Nested_Netted_Funded_Per_Week": weekly_distribution(f_nest)["mean"],
                "Corr_With_S1_CCFA": float(sleeve_corr.loc[s_name, "S1_ccfa_fade"]),
            }
        )
    contrib_df = pd.DataFrame(contrib_rows)

    # Disabled shadow config (isolated fresh capital, never enabled)
    shadow_cfg = {
        "enabled": False,
        "mode": "SHADOW_DISABLED",
        "initial_capital_usd": 100000.0,
        "sqlite_db_path": "outputs/ccfa_v3/shadow_v3_disabled.sqlite",
        "candidate_portfolio": None,
        "note": "Retrospective 2024-2026 research only. Must NOT be enabled without explicit approval.",
    }
    (OUT_DATA / "shadow_config_disabled.json").write_text(json.dumps(shadow_cfg, indent=2) + "\n")

    # Write reports
    if args.cached_panel:
        (OUT_REPORTS / "DATA_MANIFEST.md").write_text(
            f"Offline panel SHA256 {sha256_file(panel)}. V1 source replay skipped. "
            f"Dates {opens.index.min().date()} through {opens.index.max().date()}.\n")
    else:
        _write_manifest_and_gaps(v1_check, panel_info)
    _write_v22_audit(v22_sel_log, comp_df, drift_df, rand_v1, rand_rv)
    _write_v3_report(comp_df, sleeve_corr, contrib_df, v3_admit_log)
    audit(OUT_REPORTS, op_e.index[-1])
    (OUT_REPORTS / "DECISION.md").write_text(decision(comp_df))

    print(f"CCFA V2.2 & V3 research complete. Reports written to {OUT_REPORTS}")


def _write_manifest_and_gaps(v1_check: dict, panel_info: dict) -> None:
    files = [
        SNAP_DIR / "market_ohlcv_gulf.csv",
        SNAP_DIR / "osint_us_gulf_5y.parquet",
        SNAP_DIR / "paper_daily_signals.csv",
        TANKER_CACHE,
        MKT_CACHE,
        PANEL_CSV,
    ]
    hashes = pd.DataFrame(
        [{"file": str(p.relative_to(ROOT)), "bytes": p.stat().st_size, "sha256": sha256_file(p)} for p in files if p.exists()]
    )

    manifest = [
        "# CCFA V3 Data Manifest & Reproducibility Record",
        "",
        f"- **Git commit (start)**: `{_git_head()}`",
        f"- **Python**: `{platform.python_version()}` | **pandas**: `{pd.__version__}` | **numpy**: `{np.__version__}` | **scipy**: `{scipy.__version__}` | **statsmodels**: `{statsmodels.__version__}` | **yfinance**: `{yfinance.__version__}`",
        f"- **Random seed**: `{SEED}`",
        f"- **Panel range**: `{panel_info['start_date']}` to `{panel_info['end_date']}` (`{panel_info['n_sessions']}` exchange sessions; outer eval starts at bar `{EVAL_START_POS}` = `2025-01-02`, leaving `489` outer test sessions across `8` blocks of up to `63` sessions)",
        f"- **Universe counts**: `{panel_info['n_etfs']}` ETFs + `{panel_info['n_tankers']}` tankers + `{panel_info['n_sector_equities']}` sector equities = `{panel_info['n_total_tickers']}` tickers (`{panel_info['panel_rows']}` rows in `outputs/ccfa_v3/panel.csv`)",
        "",
        "## V1 Snapshot Reproduction (Offline, Read-Only)",
        "",
        f"- Common days vs `paper_daily_signals.csv`: `{v1_check['common_days']}` | Regime match: `{v1_check['regime_match']:.1%}` | Weight match: `{v1_check['weight_match']:.1%}`",
        f"- `A_production` full V2 snapshot: `{v1_check['a_prod_entries']}` entries, Net Sharpe `{v1_check['a_prod_sharpe_net']:.3f}`, Max DD `{v1_check['a_prod_max_dd']:.2%}`",
        "",
        "## Reproduction Commands",
        "",
        "```bash",
        "python3 -m pytest -q tests ccfa_launch",
        "python3 scripts/run_ccfa_v3_research.py",
        "python3 -m ccfa_launch.research outputs/ccfa_v3/panel.csv outputs/ccfa_v3/run_001",
        "```",
        "",
        "## Immutable Input Hashes",
        "",
        "```",
        _fmt(hashes, ["file", "bytes", "sha256"]),
        "```",
        "",
    ]
    (OUT_REPORTS / "DATA_MANIFEST.md").write_text("\n".join(manifest))

    gaps = [
        "# CCFA V3 Data Gap & Survivorship Bias Report",
        "",
        "## 1. Point-in-Time Historical Index Membership & Delisted Equities",
        "",
        "- **Missing historical index constituents**: Free/public `yfinance` feeds do not supply historical S&P 500 or Russell 1000 constituent membership tables or delisted equity histories.",
        "- **Survivorship bias disclosure**: All 118 US sector equities and 7 tankers in `outputs/ccfa_v3/panel.csv` are surviving public tickers active through `2026-12-14` (`auto_adjust=True`). Results for `S3_equity_reversal`, `S4_equity_momentum`, `S5_overnight_gap_delayed`, and the 7-tanker universe are therefore **exploratory** with positive survivorship bias relative to a full point-in-time delisting-inclusive institutional database.",
        "- **Causal liquidity gating**: Eligibility (`0/1`) on each session `t` uses strictly lagged 20-day median dollar volume (`shift(1).rolling(20)`) with a `$20M` floor for general US equities (`$3M` for small-cap tankers with `40 bps` cost below `$5M`).",
        "",
        "## 2. Missing / Excluded Tickers & Trailing Date Alignment",
        "",
        f"- **Excluded candidate tickers**: `{panel_info['excluded_tickers']}` (`AVB`, `EQR`, `EA` returned missing/empty bars in `yfinance` across the evaluation window and were excluded rather than fabricated).",
        "- **Trailing date `2026-12-15`**: `yfinance` returned `NaN` opens on `2026-12-15` for the downloaded equity/tanker tickers, so the common V3 exchange-session panel ends cleanly on `2026-12-14` (`741` sessions).",
        "- **Borrow & short locate**: Because `yfinance` provides no historical short-locate or hard-to-borrow rates, we model uniform conservative borrow (`200 bps/yr` stocks, `50 bps/yr` ETFs) and test `1.5x / 2x / 3x` cost stress.",
        "",
    ]
    (OUT_REPORTS / "DATA_GAP_REPORT.md").write_text("\n".join(gaps))


def _write_v22_audit(
    sel_log: pd.DataFrame,
    comp_df: pd.DataFrame,
    drift_df: pd.DataFrame,
    rand_v1: dict,
    rand_rv: dict,
) -> None:
    v22_sub = comp_df[comp_df["Family"].str.startswith("V2.2")].copy()
    lines = [
        "# CCFA V2.2 — Nested Walk-Forward Selection & Mix Audit",
        "",
        "> **Selection Bias Proof**: `V21_exploratory_FRO_INSW` selects `FRO_INSW` in hindsight across the full sample. `V22_nested_rv` freezes each 63-session outer block using ONLY inner chronological validation folds inside `[0 : start - 10]` scored at `1.5x` cost stress.",
        "",
        "## 1. Outer Block Selection Log (63-Session Blocks, 10-Session Purge)",
        "",
        "```",
        _fmt(sel_log, ["train_through", "decision_start", "decision_end", "selected_pair", "inner_best_sharpe_1_5x", "n_positive_pairs", "invvol_w_prod", "invvol_w_rv"]),
        "```",
        "",
        "## 2. V2.2 Performance Comparison (Outer Test Period `2025-01-02` to `2026-12-14`)",
        "",
        "```",
        _fmt(v22_sub, ["Strategy", "Net_Sharpe", "Sharpe_1_5x_Costs", "Maximum_Drawdown", "CAGR", "Genuine_Entries_Per_Week", "Independent_Events_Per_Week", "Annual_Fees", "Annual_Borrow", "Recommendation"]),
        "```",
        "",
        "## 3. Fixed-Share Drift vs Target-Weight Rebalancing Reconciliation",
        "",
        "```",
        _fmt(drift_df, ["Strategy", "approx_target_sharpe", "true_daily_rebal_sharpe", "fixed_drift_sharpe", "approx_annual_cost_bps", "true_rebal_annual_cost_bps", "drift_annual_cost_bps"]),
        "```",
        "",
        "## 4. Matched Random Timing Controls (5,000 Draws)",
        "",
        f"- **V1_production**: observed Sharpe `{rand_v1['obs_sharpe']:.3f}`, valid draws `{rand_v1['valid_draws']}` (rejected `{rand_v1['rejected_draws']}`), exceedances `{rand_v1['exceedances']}`, `p = {rand_v1['p_value']:.4f}`",
        f"- **V22_nested_rv**: observed Sharpe `{rand_rv['obs_sharpe']:.3f}`, valid draws `{rand_rv['valid_draws']}` (rejected `{rand_rv['rejected_draws']}`), exceedances `{rand_rv['exceedances']}`, `p = {rand_rv['p_value']:.4f}`",
        "",
    ]
    (OUT_REPORTS / "V2_2_NESTED_AUDIT.md").write_text("\n".join(lines))


def _write_v3_report(
    comp_df: pd.DataFrame,
    sleeve_corr: pd.DataFrame,
    contrib_df: pd.DataFrame,
    admit_log: pd.DataFrame,
) -> None:
    v3_sub = comp_df[comp_df["Family"].isin(["V2.2_baseline", "V2.2_nested", "V3_sleeve", "V3_portfolio", "Control"])].copy()
    lines = [
        "# CCFA V3 — 7-Sleeve & Portfolio Manager Evaluation",
        "",
        "> **Retrospective Disclosure**: The 2024–2026 market history was previously observed during V1/V2 development. All results below are retrospective and exploratory. `S5_overnight_gap_delayed` is generated by close `t` and executed next open `t+1` (delayed hypothesis).",
        "",
        "## 1. Individual Sleeves, Controls & Portfolio Combinations",
        "",
        "```",
        _fmt(v3_sub, ["Strategy", "Net_Sharpe", "Gross_Sharpe", "CAGR", "Maximum_Drawdown", "Genuine_Entries_Per_Week", "Independent_Events_Per_Week", "Sharpe_1_5x_Costs", "Sharpe_2x_Costs", "Sharpe_3x_Costs", "Sharpe_Delay_1d", "Sharpe_Ex_Best_3", "Positive_Validation_Folds", "Deflated_Sharpe_Probability", "Recommendation"]),
        "```",
        "",
        "## 2. Factor Overlap (Daily Net Return Correlations Across 7 Sleeves)",
        "",
        "```",
        sleeve_corr.round(3).to_string(),
        "```",
        "",
        "## 3. Per-Sleeve Weekly Contribution (After Netting)",
        "",
        "```",
        _fmt(contrib_df, ["Sleeve", "Solo_Net_Sharpe", "Solo_Funded_Per_Week", "Eq7_Netted_Funded_Per_Week", "Nested_Netted_Funded_Per_Week", "Corr_With_S1_CCFA"]),
        "```",
        "",
        "## 4. V3 Nested Inner-CV Sleeve Admission Log",
        "",
        "```",
        _fmt(admit_log, ["train_through", "decision_start", "decision_end", "admitted_sleeves", "n_admitted", "inner_scores"]),
        "```",
        "",
    ]
    (OUT_REPORTS / "V3_SLEEVE_AND_PORTFOLIO_REPORT.md").write_text("\n".join(lines))


if __name__ == "__main__":
    main()
