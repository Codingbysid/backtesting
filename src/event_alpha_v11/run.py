"""Resumable Event Alpha V11 runner: U3 peer expansion, S12 replication, frozen V11_0..V11_5."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.event_alpha.config import TICKER_TO_SECTOR
from src.event_alpha_v72.validation import annualized_sharpe
from src.event_alpha_v81.inputs import load_research_inputs
from src.event_alpha_v9.run import build_specs as build_v9_specs
from src.event_alpha_v9.run import simulate as simulate_v9
from src.event_alpha_v10.accounting import combine_sleeve_targets, run_physical_combined
from src.event_alpha_v10.config import V10Config
from src.event_alpha_v10.event_study import attach_forward_returns, summarize_event_study
from src.event_alpha_v10.portfolio import build_sleeve_equity_weights
from src.event_alpha_v10.statistics import paired_bootstrap_suite
from src.event_alpha_v10.validation import score_v10_book
from src.event_alpha_v10.working_capital import generate_s12_events
from src.event_alpha_v101.controls import (
    cohort_ic_summary,
    evaluate_selected_controls,
    issuer_concentration,
    leave_one_issuer_out,
    prepare_control_draws,
)
from src.event_alpha_v11.data_audit import run_guidance_feasibility
from src.event_alpha_v11.peer_universe import fetch_u3_peer_filings, generate_s12_with_peer_universe

OUT_BASE = Path("outputs/event_v11")
REPORT_DIR = Path("reports/event_v11")


def phase_data(cfg: V10Config) -> None:
    OUT_BASE.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    _, _, meta = fetch_u3_peer_filings(cfg, OUT_BASE)
    (OUT_BASE / "u3_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    guid = run_guidance_feasibility(REPORT_DIR / "GUIDANCE_FEASIBILITY.md", max_filings=20)
    (OUT_BASE / "guidance_meta.json").write_text(json.dumps(guid, indent=2), encoding="utf-8")
    cov_lines = [
        "# Event Alpha V11 — Expanded Peer Universe (`U3`) Data Coverage",
        "",
        f"- Former S&P 500 CIKs requested: `{meta['removed_ciks_requested']}`",
        f"- `companyfacts` OK: `{meta['companyfacts_ok']}` | Failed: `{meta['companyfacts_failed']}`",
        f"- `submissions` OK: `{meta['submissions_ok']}`",
        f"- Unique U3 removed-issuer filings: `{meta['u3_unique_filings']}`",
        f"- U3 normalized PIT vintages: `{meta['u3_snapshots']}`",
        f"- U3 issuers with inventory + receivables (never zero-filled): `{meta['u3_issuers_with_inv_ar']}`",
        f"- U3 tradable?: `{meta['u3_tradable']}` (peer distributions only)",
        f"- **Disclosure:** {meta['disclosure']}",
        "",
    ]
    (REPORT_DIR / "DATA_COVERAGE.md").write_text("\n".join(cov_lines), encoding="utf-8")
    print(f"V11 data complete: {meta['companyfacts_ok']} U3 companyfacts, {meta['u3_snapshots']} snapshots", flush=True)


def phase_research(cfg: V10Config) -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    run_dir = OUT_BASE / "run_001"
    if run_dir.exists():
        i = 2
        while (OUT_BASE / f"run_{i:03d}").exists():
            i += 1
        run_dir = OUT_BASE / f"run_{i:03d}"
    run_dir.mkdir(parents=True, exist_ok=False)

    u0_snaps = pd.read_parquet(cfg.out_dir / "pit_snapshots.parquet")
    u3_path = OUT_BASE / "u3_removed_snapshots.parquet"
    u3_extra = pd.read_parquet(u3_path) if u3_path.is_file() else pd.DataFrame()
    if not u3_extra.empty:
        # Align columns and keep only peer-relevant columns
        common_cols = sorted(set(u0_snaps.columns) & set(u3_extra.columns))
        all_peers = pd.concat([u0_snaps[common_cols], u3_extra[common_cols]], ignore_index=True)
    else:
        all_peers = u0_snaps.copy()

    sm = pd.read_parquet(cfg.out_dir / "security_master.parquet")
    u0_sm = sm.loc[sm["data_quality"].str.startswith("U0_")]
    issuer_map = dict(zip(u0_sm["ticker"].astype(str), u0_sm["issuer_id"].astype(str)))
    added_map = {
        str(r.ticker): pd.to_datetime(r.membership_effective_from, utc=True, errors="coerce").tz_localize(None)
        for r in u0_sm.loc[u0_sm["membership_effective_from"].notna()].itertuples(index=False)
    }

    v9_inputs = load_research_inputs(date_added=False)
    v9_u1_inputs = load_research_inputs(date_added=True)
    panels = v9_inputs["panels"]
    elig = panels["eligible"]
    opens = panels["open"]
    closes = panels["close"]
    volumes = panels["volume"]
    cal = v9_inputs["calendar"]
    cost_rt = 2.0 * cfg.equity_cost_bps / 10_000.0

    # V11_0: Original frozen S12 with U0 peers
    s12_u0_ev, s12_u0_st, s12_u0_meta = generate_s12_events(u0_snaps, elig, cfg)
    # V11_1: Exact S12 rule with U3 expanded peer universe, trading U0 eligible equities only
    s12_u3_ev, s12_u3_st, s12_u3_meta = generate_s12_with_peer_universe(u0_snaps, all_peers, elig, cfg)
    # V11_2: S12 with U3 peer universe + U1 date-added filtered tradable universe
    s12_u3_u1_ev = [e for e in s12_u3_ev if (e.ticker not in added_map) or (pd.Timestamp(e.signal_date) >= added_map[e.ticker])]

    peer_comp = pd.DataFrame(
        [
            {"variant": "U0_peers (V11_0)", "peer_issuers_total": int(u0_snaps["issuer_id"].nunique()), **s12_u0_meta},
            {"variant": "U3_peers (V11_1)", "peer_issuers_total": int(all_peers["issuer_id"].nunique()), **s12_u3_meta},
        ]
    )
    peer_comp.to_csv(REPORT_DIR / "PEER_UNIVERSE_COMPARISON.csv", index=False)

    # Event studies & corrected matched random controls for U0 vs U3
    rep_lines = ["# Event Alpha V11 — S12 Replication Across Peer Universes (40d Horizon)", ""]
    for lbl, st_df in [("V11_0 (U0 peers)", s12_u0_st), ("V11_1 (U3 peers)", s12_u3_st)]:
        st_fwd = attach_forward_returns(st_df, opens, (40,), cost_rt=cost_rt)
        ev_df, q_df, ic_df = summarize_event_study(st_fwd, lbl, 40, (40,))
        coh = cohort_ic_summary(st_fwd, "signal_date", "industry_pct", "fwd_net_40")
        coh_s = cohort_ic_summary(st_fwd, "signal_date", "industry_pct", "fwd_vs_sec_40")
        conc = issuer_concentration(st_fwd.dropna(subset=["fwd_net_40"]), "ticker")
        loo = leave_one_issuer_out(st_fwd, "ticker", "industry_pct", "fwd_net_40")
        sel = st_df.loc[st_df["is_top20"].eq(True)].copy()
        recs, draws = prepare_control_draws(sel, elig, closes, volumes, TICKER_TO_SECTOR, issuer_map, draws=500, seed=42)
        rc = evaluate_selected_controls(recs, draws, opens, horizon=40, cost_rt=cost_rt, block_len=40, n_boot=2000, seed=42)
        rep_lines.extend(
            [
                f"## {lbl}",
                f"- Study obs: `{len(st_df)}` | Unique issuers: `{conc.get('unique_issuers', 0)}` | Eff. issuers (`1/HHI`): `{conc.get('effective_issuer_count', 0):.2f}`",
                f"- Pooled net Rank IC: `{coh['pooled_ic']:.4f}` | Cohort mean IC: `{coh['cohort_mean_ic']:.4f}` (`n={coh['n_cohorts']}` qtrs)",
                f"- Pooled sector-adj IC: `{coh_s['pooled_ic']:.4f}` | LOO IC range: `[{loo['rank_ic'].min():.4f}, {loo['rank_ic'].max():.4f}]`" if not loo.empty else "- LOO IC: N/A",
                f"- Corrected matched control (`500` draws): excess `{rc.get('mean_excess_bps', np.nan):+.2f} bps`, tail_frac `{rc.get('control_tail_fraction', np.nan):.4f}`, clu 95% CI `[{rc.get('issuer_clustered_ci_low_bps', np.nan):.1f}, {rc.get('issuer_clustered_ci_high_bps', np.nan):.1f}]`, blk 95% CI `[{rc.get('calendar_block_ci_low_bps', np.nan):.1f}, {rc.get('calendar_block_ci_high_bps', np.nan):.1f}]`",
                "```",
                ev_df.to_string(index=False),
                "```",
                "```",
                q_df.to_string(index=False),
                "```",
                "",
            ]
        )
    (REPORT_DIR / "S12_REPLICATION.md").write_text("\n".join(rep_lines), encoding="utf-8")

    # Portfolio simulations: V11_0, V11_1, V11_2, V11_3 (DATA_BLOCKED), V11_4, V11_5
    v9_specs = build_v9_specs(v9_inputs)
    zero_etf = pd.DataFrame(0.0, index=cal, columns=v9_inputs["etf_names"])
    alloc_unit = pd.DataFrame({"equity": 1.0, "defensive": 0.0}, index=cal)

    def _run_portfolio_set(mult=1.0, delay=0, cash=True, haircut=0.005):
        v9_0 = simulate_v9(v9_inputs, v9_specs["V9_0"], multiplier=mult, delay=delay, cash=cash, haircut=haircut)
        v9_2 = simulate_v9(v9_inputs, v9_specs["V9_2"], multiplier=mult, delay=delay, cash=cash, haircut=haircut)
        w0, r0, p0, _ = build_sleeve_equity_weights(s12_u0_ev, panels, cal, cfg.target_vol)
        w1, r1, p1, _ = build_sleeve_equity_weights(s12_u3_ev, panels, cal, cfg.target_vol)
        w2, r2, p2, _ = build_sleeve_equity_weights(s12_u3_u1_ev, v9_u1_inputs["panels"], cal, cfg.target_vol)

        eq4, et4, al4, _ = combine_sleeve_targets(
            v9_inputs["equity_weights"], v9_inputs["etf_targets"], v9_specs["V9_0"]["allocation"], 0.80,
            {"S12": w1}, {"S12": 0.20}, {"base": v9_0["daily"]["net_ret"], "S12": r1}, cal, cfg.target_vol,
        )
        eq5, et5, al5, _ = combine_sleeve_targets(
            v9_inputs["equity_weights"], v9_inputs["etf_targets"], v9_specs["V9_2"]["allocation"], 0.80,
            {"S12": w1}, {"S12": 0.20}, {"base": v9_2["daily"]["net_ret"], "S12": r1}, cal, cfg.target_vol,
        )
        return {
            "V9_0_REF": {"book": v9_0, "spec": {"label": "V9_0 ref", "benchmark": "V9_0_REF"}, "eq_weights": v9_inputs["equity_weights"], "etf_targets": v9_inputs["etf_targets"], "base_plans": v9_inputs["plans"], "fund_plans": {}},
            "V9_2_REF": {"book": v9_2, "spec": {"label": "V9_2 ref", "benchmark": "V9_2_REF"}, "eq_weights": v9_inputs["equity_weights"], "etf_targets": v9_inputs["etf_targets"], "base_plans": v9_inputs["plans"], "fund_plans": {}},
            "V11_0": {"book": run_physical_combined(w0, zero_etf, alloc_unit, v9_inputs, mult, delay, cash, haircut), "spec": {"label": "S12 U0 peers", "benchmark": "V11_0"}, "eq_weights": w0, "etf_targets": zero_etf, "base_plans": [], "fund_plans": {"S12": p0}},
            "V11_1": {"book": run_physical_combined(w1, zero_etf, alloc_unit, v9_inputs, mult, delay, cash, haircut), "spec": {"label": "S12 U3 peers (U0 trade)", "benchmark": "V11_0"}, "eq_weights": w1, "etf_targets": zero_etf, "base_plans": [], "fund_plans": {"S12": p1}},
            "V11_2": {"book": run_physical_combined(w2, zero_etf, alloc_unit, v9_u1_inputs, mult, delay, cash, haircut), "spec": {"label": "S12 U3 peers (U1 trade)", "benchmark": "V11_0"}, "eq_weights": w2, "etf_targets": zero_etf, "base_plans": [], "fund_plans": {"S12": p2}},
            "V11_4": {"book": run_physical_combined(eq4, et4, al4, v9_inputs, mult, delay, cash, haircut), "spec": {"label": "80% V9_0 + 20% V11_1", "benchmark": "V9_0_REF"}, "eq_weights": eq4, "etf_targets": et4, "base_plans": v9_inputs["plans"], "fund_plans": {"S12": p1}},
            "V11_5": {"book": run_physical_combined(eq5, et5, al5, v9_inputs, mult, delay, cash, haircut), "spec": {"label": "80% V9_2 + 20% V11_1", "benchmark": "V9_2_REF"}, "eq_weights": eq5, "etf_targets": et5, "base_plans": v9_inputs["plans"], "fund_plans": {"S12": p1}},
        }

    base = _run_portfolio_set()
    s15 = _run_portfolio_set(mult=1.5)
    s20 = _run_portfolio_set(mult=2.0)
    d1 = _run_portfolio_set(delay=1)

    rows = []
    daily_rets = {}
    for bid in ("V9_0_REF", "V9_2_REF", "V11_0", "V11_1", "V11_2", "V11_4", "V11_5"):
        ent = base[bid]
        q_lbl = "PARTIAL_POINT_IN_TIME" if bid == "V11_2" else ("EXPOST_U3_PEERS_U0_TRADE" if bid in ("V11_1", "V11_4", "V11_5") else "SURVIVOR_UNIVERSE")
        stresses = {
            "stress": annualized_sharpe(s15[bid]["book"]["daily"]["net_ret"]),
            "double": annualized_sharpe(s20[bid]["book"]["daily"]["net_ret"]),
            "delay1": annualized_sharpe(d1[bid]["book"]["daily"]["net_ret"]),
        }
        r = score_v10_book(bid, ent, v9_u1_inputs if bid == "V11_2" else v9_inputs, stresses, cfg, quality=q_lbl)
        r["corr_v9_0"] = float(ent["book"]["daily"]["net_ret"].corr(base["V9_0_REF"]["book"]["daily"]["net_ret"]))
        rows.append(r)
        daily_rets[bid] = ent["book"]["daily"]["net_ret"]

    # Record V11_3 explicitly as DATA_BLOCKED
    rows.append({"book": "V11_3", "label": "S12 full PIT tradable universe", "data_quality": "DATA_BLOCKED", "strict_pass": False, "minimum_frequency_pass": False, "gate_verdict": "DATA_BLOCKED"})

    comp = pd.DataFrame(rows)
    comp.to_csv(REPORT_DIR / "STRATEGY_COMPARISON.csv", index=False)
    comp.to_csv(run_dir / "comparison.csv", index=False)
    pd.DataFrame(daily_rets).to_parquet(run_dir / "daily_returns.parquet")

    # Paired bootstrap (5000 draws, seed 42, blocks 20 & 60)
    rf = v9_inputs["risk_free"]
    boot_rows = []
    for bid, bench in [("V11_1", "V11_0"), ("V11_2", "V11_0"), ("V11_4", "V9_0_REF"), ("V11_5", "V9_2_REF")]:
        res = paired_bootstrap_suite(daily_rets[bid], daily_rets[bench], rf, blocks=(20, 60), draws=5000, seed=42)
        for item in res:
            item["book"] = bid
            item["benchmark"] = bench
            boot_rows.append(item)
    boot_df = pd.DataFrame(boot_rows)
    (REPORT_DIR / "BOOTSTRAP_REPORT.md").write_text(
        "# Event Alpha V11 — Paired Circular Block Bootstrap (5,000 draws, seed 42)\n\n```\n" + boot_df.to_string(index=False) + "\n```\n",
        encoding="utf-8",
    )

    # Final V11 decision
    disp_cols = [c for c in ["book", "data_quality", "funded_equity_events", "entries_per_week", "etf_episodes",
                             "net_sharpe", "excess_sharpe", "session_cagr", "max_drawdown", "annual_vol",
                             "avg_physical_cash", "stress_1_5x_sr", "stress_2_0x_sr", "delay_1d_sr",
                             "event_expectancy", "recent_2025_2026_sr", "corr_v9_0", "strict_pass", "minimum_frequency_pass"] if c in comp.columns]
    any_strict = bool(comp["strict_pass"].fillna(False).any())
    verdict = "ELIGIBLE_FOR_FORWARD_SHADOW_REVIEW" if any_strict else "REJECT"
    dec_md = [
        "# Event Alpha V11 — Final Decision Report",
        "",
        f"**Primary Verdict:** `{verdict}`",
        "",
        "- `U2` (full historical tradable universe with delisting returns): **`DATA_BLOCKED`** (`V11_3` marked `DATA_BLOCKED`).",
        "- `U3` (expanded ex-post removed S&P 500 peer universe): Used strictly for peer distributions, never traded.",
        "- All `2016–2026` metrics are retrospective.",
        "",
        "## Peer Coverage Comparison",
        "```",
        peer_comp.to_string(index=False),
        "```",
        "",
        "## Strategy Comparison",
        "```",
        comp[disp_cols].to_string(index=False),
        "```",
        "",
    ]
    (REPORT_DIR / "DECISION.md").write_text("\n".join(dec_md), encoding="utf-8")
    print(f"V11 research complete -> {run_dir} | Verdict: {verdict}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("data", "research", "all"), default="all")
    args = parser.parse_args()
    cfg = V10Config()
    if args.phase in ("data", "all"):
        phase_data(cfg)
    if args.phase in ("research", "all"):
        phase_research(cfg)


if __name__ == "__main__":
    main()
