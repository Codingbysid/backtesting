"""
End-to-End Event Alpha Research Runner (2016-2026, Free Public Data Only)
-------------------------------------------------------------------------
Executes:
  1. 10-year yfinance OHLCV + lagged liquidity mask
  2. Real SEC EDGAR Form 4 open-market insider purchase extraction + timestamp causality
  3. Event studies across 3 independent non-ML alpha families:
       - S1_form4_cluster
       - S2_abn_vol_cont
       - S3_ind_dislocation
  4. Independent overlapping-position portfolio accounting (gross<=100%, pos<=10%,
     sector<=30%, concurrent<=15, long-only, Next-Open execution, no forced quotas)
  5. Purged walk-forward CV, frozen final evaluation (2025-2026), block bootstrap,
     DSR, matched random-entry benchmark, ex-best-3/5 sensitivity, and 1.0x/1.5x/2.0x costs
  6. Generates all reports, CSVs, and Plotly HTML dashboard under reports/ & outputs/.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.event_alpha.config import EQUITY_UNIVERSE, EventAlphaConfig, SECTOR_TO_ETF
from src.event_alpha.dashboard import generate_event_alpha_dashboard
from src.event_alpha.data_loader import fetch_or_load_event_ohlcv
from src.event_alpha.portfolio import simulate_overlapping_events
from src.event_alpha.sec_form4 import load_or_build_form4_purchases
from src.event_alpha.signals import (
    EventCandidate,
    generate_abnormal_volume_events,
    generate_form4_cluster_events,
    generate_industry_dislocation_events,
)
from src.event_alpha.validation import (
    block_bootstrap_sharpe,
    compute_weekly_distribution,
    deflated_sharpe_ratio,
    ex_best_trades_sensitivity,
    matched_random_entry_benchmark,
    purged_walk_forward_folds,
)


def _trial_grid(
    panels: dict[str, pd.DataFrame],
    form4_df: pd.DataFrame,
    opens: pd.DataFrame,
    cfg: EventAlphaConfig,
) -> tuple[list[dict[str, Any]], dict[str, list[EventCandidate]]]:
    """Run pre-registered simple parameter grid strictly without tuning on the frozen 2025-2026 holdout."""
    trials: list[dict[str, Any]] = []
    event_sets: dict[str, list[EventCandidate]] = {}

    # Family 1: SEC Form 4 Clusters
    for min_ins in (2, 3):
        for hold in (10, 20):
            tag = f"S1_form4_ins{min_ins}_h{hold}"
            evs = generate_form4_cluster_events(
                form4_df,
                panels["eligible"],
                min_insiders=min_ins,
                cluster_window_days=10,
                min_cluster_usd=100_000.0,
                hold_bars=hold,
                sleeve_name="S1_form4_cluster",
            )
            event_sets[tag] = evs
            res_dev = simulate_overlapping_events(evs, opens, cfg, eval_start=cfg.start_date, eval_end="2024-12-31")
            res_full = simulate_overlapping_events(evs, opens, cfg)
            m_d, m_f = res_dev["metrics"], res_full["metrics"]
            trials.append(
                {
                    "trial_id": tag,
                    "family": "S1_form4_cluster",
                    "params": f"min_ins={min_ins},hold={hold}",
                    "dev_trades": m_d["n_trades"],
                    "dev_sharpe": m_d["net_sharpe"],
                    "dev_expect_bps": m_d["expectancy_bps"],
                    "full_trades": m_f["n_trades"],
                    "full_trades_wk": m_f["trades_per_week"],
                    "full_sharpe": m_f["net_sharpe"],
                    "full_cagr_pct": m_f["cagr_pct"],
                    "full_max_dd_pct": m_f["max_dd_pct"],
                }
            )

    # Family 2: Abnormal Volume Continuation
    for vz in (2.0, 2.5, 3.0):
        for hold in (5, 10):
            tag = f"S2_vol_z{vz}_h{hold}"
            evs = generate_abnormal_volume_events(
                panels, vol_z_thresh=vz, min_ret_1d=0.02, hold_bars=hold, sleeve_name="S2_abn_vol_cont"
            )
            event_sets[tag] = evs
            res_dev = simulate_overlapping_events(evs, opens, cfg, eval_start=cfg.start_date, eval_end="2024-12-31")
            res_full = simulate_overlapping_events(evs, opens, cfg)
            m_d, m_f = res_dev["metrics"], res_full["metrics"]
            trials.append(
                {
                    "trial_id": tag,
                    "family": "S2_abn_vol_cont",
                    "params": f"vol_z={vz},hold={hold}",
                    "dev_trades": m_d["n_trades"],
                    "dev_sharpe": m_d["net_sharpe"],
                    "dev_expect_bps": m_d["expectancy_bps"],
                    "full_trades": m_f["n_trades"],
                    "full_trades_wk": m_f["trades_per_week"],
                    "full_sharpe": m_f["net_sharpe"],
                    "full_cagr_pct": m_f["cagr_pct"],
                    "full_max_dd_pct": m_f["max_dd_pct"],
                }
            )

    # Family 3: Industry-Relative Dislocations
    for iz in (2.0, 2.5):
        for hold in (5, 10):
            tag = f"S3_ind_z{iz}_h{hold}"
            evs = generate_industry_dislocation_events(
                panels, z_thresh=iz, lookback=5, hold_bars=hold, sleeve_name="S3_ind_dislocation"
            )
            event_sets[tag] = evs
            res_dev = simulate_overlapping_events(evs, opens, cfg, eval_start=cfg.start_date, eval_end="2024-12-31")
            res_full = simulate_overlapping_events(evs, opens, cfg)
            m_d, m_f = res_dev["metrics"], res_full["metrics"]
            trials.append(
                {
                    "trial_id": tag,
                    "family": "S3_ind_dislocation",
                    "params": f"ex_z={iz},hold={hold}",
                    "dev_trades": m_d["n_trades"],
                    "dev_sharpe": m_d["net_sharpe"],
                    "dev_expect_bps": m_d["expectancy_bps"],
                    "full_trades": m_f["n_trades"],
                    "full_trades_wk": m_f["trades_per_week"],
                    "full_sharpe": m_f["net_sharpe"],
                    "full_cagr_pct": m_f["cagr_pct"],
                    "full_max_dd_pct": m_f["max_dd_pct"],
                }
            )

    return trials, event_sets


def main() -> int:
    cfg = EventAlphaConfig()
    rep_dir = Path("reports/event_alpha")
    out_dir = Path("outputs/event_alpha")
    rep_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    print("[1/6] Loading 2016-2026 equity & ETF OHLCV universe...")
    panels, ohlcv_audit = fetch_or_load_event_ohlcv(cfg)
    opens = panels["open"]
    elig = panels["eligible"]
    print(f"      -> {ohlcv_audit['n_sessions']} sessions ({ohlcv_audit['start_date']} -> {ohlcv_audit['end_date']}), {ohlcv_audit['n_equities_available']} equities")

    print("[2/6] Loading real SEC EDGAR Form 4 open-market purchases (2016-2026)...")
    form4_df, form4_audit = load_or_build_form4_purchases(cfg, opens.index)
    print(f"      -> {form4_audit['total_purchase_rows']} purchase rows across {form4_audit['unique_tickers']} tickers ({form4_audit['pct_exact_acceptance_ts']}% exact timestamps)")

    print("[3/6] Running non-ML event studies & full trial registry...")
    trials_list, event_sets = _trial_grid(panels, form4_df, opens, cfg)
    trials_df = pd.DataFrame(trials_list)
    n_total_trials = len(trials_df) + 3  # + combined combinations tested

    # Select canonical baseline sleeve specs strictly from pre-registered design (no holdout fitting)
    s1_events = event_sets["S1_form4_ins2_h20"]
    s2_events = event_sets["S2_vol_z2.5_h10"]
    s3_events = event_sets["S3_ind_z2.0_h5"]
    comb_events = sorted(s1_events + s2_events + s3_events, key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve))

    sleeve_map: dict[str, list[EventCandidate]] = {
        "S1_form4_cluster": s1_events,
        "S2_abn_vol_cont": s2_events,
        "S3_ind_dislocation": s3_events,
        "Combined_3_Sleeves": comb_events,
        # Exploratory ablation. Re-run admission with capacity freed by excluding S3.
        "S1_S2_exploratory": s1_events + s2_events,
    }

    print("[4/6] Simulating overlapping portfolios, cost stress, delay & validation...")
    comp_rows: list[dict[str, Any]] = []
    sleeve_dailies: dict[str, pd.DataFrame] = {}
    wf_summaries: dict[str, pd.DataFrame] = {}
    detail_stats: dict[str, Any] = {}

    for label, evs in sleeve_map.items():
        res_full = simulate_overlapping_events(evs, opens, cfg, cost_multiplier=1.0)
        res_dev = simulate_overlapping_events(evs, opens, cfg, cost_multiplier=1.0, eval_start=cfg.start_date, eval_end="2024-12-31")
        res_froz = simulate_overlapping_events(evs, opens, cfg, cost_multiplier=1.0, eval_start=cfg.frozen_eval_start)
        res_15x = simulate_overlapping_events(evs, opens, cfg, cost_multiplier=1.5)
        res_20x = simulate_overlapping_events(evs, opens, cfg, cost_multiplier=2.0)
        res_d1 = simulate_overlapping_events(evs, opens, cfg, cost_multiplier=1.0, delay_bars=1)

        wf_df = purged_walk_forward_folds(evs, opens, cfg, max_hold_bars=20, cost_multiplier=1.0)
        pos_folds = float((wf_df["net_sharpe"] > 0.0).mean() * 100.0) if not wf_df.empty else 0.0
        boot = block_bootstrap_sharpe(res_full["daily"]["net_ret"], block_len=20, n_boot=1000)
        dsr = deflated_sharpe_ratio(res_full["daily"]["net_ret"], n_trials=n_total_trials)
        ex_best = ex_best_trades_sensitivity(res_full["trades"], res_full["daily"])

        mf = res_full["metrics"]
        comp_rows.append(
            {
                "strategy": label,
                "n_trades": mf["n_trades"],
                "trades_per_wk": mf["trades_per_week"],
                "full_net_sharpe": mf["net_sharpe"],
                "cagr_pct": mf["cagr_pct"],
                "max_dd_pct": mf["max_dd_pct"],
                "win_rate_pct": mf["win_rate_pct"],
                "expectancy_bps": mf["expectancy_bps"],
                "dev_sharpe_16_24": res_dev["metrics"]["net_sharpe"],
                "frozen_sharpe_25_26": res_froz["metrics"]["net_sharpe"],
                "frozen_trades": res_froz["metrics"]["n_trades"],
                "sharpe_1_5x_cost": res_15x["metrics"]["net_sharpe"],
                "sharpe_2_0x_cost": res_20x["metrics"]["net_sharpe"],
                "sharpe_delay_1d": res_d1["metrics"]["net_sharpe"],
                "wf_pos_fold_pct": round(pos_folds, 1),
                "boot_ci95_low": boot["ci95_low"],
                "boot_ci95_high": boot["ci95_high"],
                "dsr": dsr["dsr"],
                "ex_best3_sharpe": ex_best.get("ex_best_3", {}).get("daily_sharpe", 0.0),
                "ex_best5_sharpe": ex_best.get("ex_best_5", {}).get("daily_sharpe", 0.0),
            }
        )
        if label != "Combined_3_Sleeves":
            sleeve_dailies[label] = res_full["daily"]
        wf_summaries[label] = wf_df
        detail_stats[label] = {
            "full": res_full,
            "dev": res_dev,
            "frozen": res_froz,
            "cost_1_5x": res_15x,
            "cost_2_0x": res_20x,
            "delay_1d": res_d1,
            "boot": boot,
            "dsr": dsr,
            "ex_best": ex_best,
        }

    comb_res = detail_stats["Combined_3_Sleeves"]["full"]
    comb_trades = comb_res["trades"]
    comb_daily = comb_res["daily"]

    # Matched random-entry benchmark (200 draws matching Combined trade count & mean hold)
    avg_hold = int(round(comb_trades["hold_bars"].mean())) if not comb_trades.empty else 7
    rand_bench = matched_random_entry_benchmark(
        n_target_trades=len(comb_trades),
        avg_hold_bars=avg_hold,
        eligible=elig,
        opens=opens,
        cfg=cfg,
        n_draws=200,
    )
    obs_comb_sr = comb_res["metrics"]["net_sharpe"]
    rand_p = float(np.mean([sr >= obs_comb_sr for sr in rand_bench.get("_raw_srs", [])])) if rand_bench.get("_raw_srs") else 1.0

    # SPY passive benchmark over exact same dates
    spy_o = opens["SPY"]
    spy_ret = spy_o.shift(-1).div(spy_o).sub(1.0).fillna(0.0)
    spy_sd = float(spy_ret.std(ddof=1))
    spy_sr = round(float(spy_ret.mean() / spy_sd * np.sqrt(252.0)), 4) if spy_sd > 1e-12 else 0.0
    spy_nav = (1.0 + spy_ret).cumprod()
    spy_dd = round(float((spy_nav / spy_nav.cummax() - 1.0).min() * 100.0), 2)
    spy_cagr = round(float((spy_nav.iloc[-1] ** (252.0 / max(len(spy_ret), 1)) - 1.0) * 100.0), 2)

    comparison_df = pd.DataFrame(comp_rows)
    weekly_df = compute_weekly_distribution(comb_trades, opens.index)

    print("[5/6] Writing deliverables & interactive dashboard...")
    comparison_df.to_csv(rep_dir / "STRATEGY_COMPARISON.csv", index=False)
    comb_trades.to_csv(rep_dir / "TRADE_LEDGER.csv", index=False)
    weekly_df.to_csv(rep_dir / "WEEKLY_DISTRIBUTION.csv", index=False)
    weekly_books = {}
    for label, stats in detail_stats.items():
        result = stats["full"]
        dist = compute_weekly_distribution(result["trades"], result["daily"].index)
        weekly_books[label] = dist.set_index("week")["total_entries"]
        if label == "S1_S2_exploratory":
            result["trades"].to_csv(rep_dir / "S1_S2_LEDGER.csv", index=False)
    pd.DataFrame(weekly_books).to_csv(rep_dir / "WEEKLY_BY_BOOK.csv")
    trials_df.to_csv(out_dir / "research_trials.csv", index=False)

    generate_event_alpha_dashboard(
        combined_daily=comb_daily,
        sleeve_dailies=sleeve_dailies,
        weekly_df=weekly_df,
        comparison_df=comparison_df,
        frozen_eval_start=cfg.frozen_eval_start,
        out_html=out_dir / "event_alpha_dashboard.html",
    )

    (rep_dir / "event_alpha_dashboard.html").write_bytes((out_dir / "event_alpha_dashboard.html").read_bytes())

    # 1. EVENT_ALPHA_ARCHITECTURE.md
    (rep_dir / "EVENT_ALPHA_ARCHITECTURE.md").write_text(
        "\n".join(
            [
                "# Event Alpha Engine Architecture",
                "",
                "## Module Layout",
                "- `src/event_alpha/config.py`: Frozen universe (121 GICS sector equities + 11 sector ETFs + `SPY`), hard exposure caps, cost multipliers, and walk-forward boundaries.",
                "- `src/event_alpha/data_loader.py`: 2016–2026 `yfinance` adjusted OHLCV cache and strictly lagged (`t-1`) 20-day liquidity eligibility (`ADV >= $5M`, `price >= $5`).",
                "- `src/event_alpha/sec_form4.py`: Real SEC EDGAR Form 3/4/5 bulk ZIP extractor (`TRANS_CODE=='P'`, `TRANS_ACQUIRED_DISP_CD=='A'`), amendment `4/A` resolution, duplicate suppression, issuer CIK/ticker mapping, and causal ET `< 15:45` acceptance timestamp gating.",
                "- `src/event_alpha/signals.py`: Three non-ML causal event generators (`S1_form4_cluster`, `S2_abn_vol_cont`, `S3_ind_dislocation`).",
                "- `src/event_alpha/portfolio.py`: Independent overlapping-position accounting engine tracking distinct funded lots at Next-Open execution (`open[t+1]` entry -> `open[t+1+hold]` exit).",
                "- `src/event_alpha/validation.py`: Expanding-window purged walk-forward validation, frozen holdout (`2025-01-01+`), block bootstrap CIs, DSR, matched random-entry control, and ex-best-3/5 trade sensitivity.",
                "",
                "## Hard Research Constraints",
                f"- Long-only (`long_only={cfg.long_only}`), zero leverage, no forced trade quotas",
                f"- Max gross exposure: `{cfg.max_gross_exposure * 100:.0f}%` | Max position: `{cfg.max_position_weight * 100:.0f}%` | Max sector: `{cfg.max_sector_exposure * 100:.0f}%` | Max concurrent: `{cfg.max_concurrent_positions}`",
                f"- Baseline cost: `{cfg.one_way_cost_bps:.1f} bps` per side (`{cfg.one_way_cost_bps * 2:.1f} bps` round-trip), Next-Open execution",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    # 2. DATA_QUALITY_AUDIT.md
    (rep_dir / "DATA_QUALITY_AUDIT.md").write_text(
        "\n".join(
            [
                "# Event Alpha Data Quality & Survivorship Audit (2016–2026)",
                "",
                "## 1. Equity & ETF OHLCV (`yfinance`, Real Public Market Data)",
                f"- **Calendar:** `{ohlcv_audit['start_date']}` -> `{ohlcv_audit['end_date']}` (`{ohlcv_audit['n_sessions']}` SPY-anchored trading sessions)",
                f"- **Universe Coverage:** `{ohlcv_audit['n_equities_available']}/121` equities loaded; missing tickers: `{ohlcv_audit['missing_tickers']}`",
                f"- **Partial-History Equities (<99% bars):** `{ohlcv_audit['partial_history_tickers']}`",
                f"- **Average Lagged Eligible Equities/Day:** `{ohlcv_audit['avg_daily_eligible_equities']}` (`median ADV_20 >= $5M`, `price >= $5`)",
                "",
                "## 2. SEC EDGAR Form 4 Open-Market Purchases",
                f"- **Source:** SEC EDGAR Quarterly Form 345 Datasets (`{form4_audit.get('quarters_ok', 'cached')}` quarters loaded, missing/future: `{form4_audit.get('quarters_missing', [])}`)",
                f"- **Filtered Open-Market Purchase Rows (`TRANS_CODE=='P'`, `A`):** `{form4_audit['total_purchase_rows']}` rows across `{form4_audit['unique_tickers']}` universe issuers (`{form4_audit['unique_filings']}` unique filings)",
                f"- **Signal Date Span:** `{form4_audit['date_min']}` -> `{form4_audit['date_max']}`",
                f"- **Exact SEC `acceptanceDateTime` Enrichment:** `{form4_audit['pct_exact_acceptance_ts']}%` of filings matched exact SEC UTC acceptance timestamps (pre-15:45 ET assigned same trading day; >=15:45 ET or un-timestamped shifted conservatively to next trading day).",
                "",
                "## 3. Explicit Disclosures (Survivorship, Delisting & Examined Dates)",
                f"- **Survivorship & Delisting Bias:** {ohlcv_audit['survivorship_note']} Long-only alpha metrics on a surviving contemporary large-cap cohort carry upward survivorship bias relative to CRSP/Sharadar delisting-adjusted universes and must be discounted before live deployment.",
                "- **Previously Examined Dates Disclosure:** Dates `2024-01-02` through `2026-12-14` for these 121 equities were previously loaded during CCFA V3 sector research; `2016-01-01` through `2023-12-31` and all SEC Form 4 insider purchase clusters were completely unexamined prior to Event Alpha.",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    # 3. EVENT_STUDY.md
    (rep_dir / "EVENT_STUDY.md").write_text(
        "\n".join(
            [
                "# Event Study & Full Trial Registry (Zero ML)",
                "",
                f"DSR trial budget **{n_total_trials}**. The S1+S2 ablation was added after observing 2025–2026 and is retrospective.",
                "",
                trials_df.to_markdown(index=False),
                "",
                "## Matched Random-Entry Benchmark & Ex-Best Trade Checks (`Combined_3_Sleeves`)",
                f"- **Combined Observed Net Sharpe:** `{obs_comb_sr:.4f}` | **Matched Random Median Sharpe (`{rand_bench['draws']}` draws):** `{rand_bench['median_sr']:.4f}` (`p95 = {rand_bench['p95_sr']:.4f}`, empirical `p = {rand_p:.4f}`)",
                f"- **Ex-Best-3 Trades:** Sharpe `{detail_stats['Combined_3_Sleeves']['ex_best'].get('ex_best_3', {}).get('daily_sharpe', 0.0):.4f}` (expectancy `{detail_stats['Combined_3_Sleeves']['ex_best'].get('ex_best_3', {}).get('expectancy_bps', 0.0):.2f} bps`)",
                f"- **Ex-Best-5 Trades:** Sharpe `{detail_stats['Combined_3_Sleeves']['ex_best'].get('ex_best_5', {}).get('daily_sharpe', 0.0):.4f}` (expectancy `{detail_stats['Combined_3_Sleeves']['ex_best'].get('ex_best_5', {}).get('expectancy_bps', 0.0):.2f} bps`)",
                f"- **SPY Buy-and-Hold Reference (`2016-2026`):** Sharpe `{spy_sr:.4f}`, CAGR `{spy_cagr:.2f}%`, Max DD `{spy_dd:.2f}%`",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    # 4. WALK_FORWARD_REPORT.md
    wf_lines = [
        "# Walk-Forward & Frozen Holdout Validation Report",
        "",
        f"Expanding-window Purged Walk-Forward (`min_train={cfg.wf_min_train_bars}d`, `step={cfg.wf_step_bars}d`, `purge=20d`, `embargo={cfg.wf_embargo_bars}d`) up to `2024-12-31`, followed by **Frozen Evaluation Window (`{cfg.frozen_eval_start}` -> `{ohlcv_audit['end_date']}`)**.",
        "",
        "## Combined 3-Sleeve Purged Walk-Forward Folds",
        "",
        wf_summaries["Combined_3_Sleeves"].to_markdown(index=False),
        "",
        "## Individual Sleeve & Portfolio Summary",
        "",
        comparison_df[["strategy", "n_trades", "trades_per_wk", "full_net_sharpe", "dev_sharpe_16_24", "frozen_sharpe_25_26", "wf_pos_fold_pct", "boot_ci95_low", "boot_ci95_high", "dsr"]].to_markdown(index=False),
    ]
    (rep_dir / "WALK_FORWARD_REPORT.md").write_text("\n".join(wf_lines) + "\n", encoding="utf-8")

    # 5. COST_SENSITIVITY.md
    cost_cols = ["strategy", "n_trades", "expectancy_bps", "full_net_sharpe", "sharpe_1_5x_cost", "sharpe_2_0x_cost", "sharpe_delay_1d", "max_dd_pct"]
    (rep_dir / "COST_SENSITIVITY.md").write_text(
        "\n".join(
            [
                "# Cost & Execution Delay Sensitivity Report",
                "",
                f"Baseline transaction cost: `{cfg.one_way_cost_bps:.1f} bps` per side (`{cfg.one_way_cost_bps * 2:.1f} bps` round-trip); stress tests at `1.5x` (`{cfg.one_way_cost_bps * 1.5:.1f} bps`/side), `2.0x` (`{cfg.one_way_cost_bps * 2.0:.1f} bps`/side), and `+1 bar` Next-Open delay.",
                "",
                comparison_df[cost_cols].to_markdown(index=False),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    # 6. FINAL_RECOMMENDATION.md
    cm = comb_res["metrics"]
    c_row = comparison_df[comparison_df["strategy"] == "Combined_3_Sleeves"].iloc[0]
    targets_met = {
        "freq_2_3_per_wk": cm["frequency_pass"],
        "net_sharpe_ge_1_40": cm["net_sharpe"] >= 1.40,
        "max_dd_le_12pct": abs(cm["max_dd_pct"]) <= 12.0,
        "pos_expectancy": cm["expectancy_bps"] > 0.0,
        "pos_at_1_5x_cost": c_row["sharpe_1_5x_cost"] > 0.0,
        "wf_folds_ge_75pct": c_row["wf_pos_fold_pct"] >= 75.0,
    }
    n_pass = sum(bool(v) for v in targets_met.values())
    verdict = "PROMOTE_TO_PAPER_RESEARCH" if n_pass == len(targets_met) else "ITERATE_OR_EXPAND_UNIVERSE"

    (rep_dir / "FINAL_RECOMMENDATION.md").write_text(
        "\n".join(
            [
                "# Event Alpha Engine — Final Recommendation",
                "",
                f"## Verdict: **`{verdict}`** (`{n_pass}/{len(targets_met)}` Quantitative Targets Cleared)",
                "",
                "| Target | Threshold | Observed (`Combined_3_Sleeves`) | Pass |",
                "| --- | --- | ---: | --- |",
                f"| Trade Frequency | 2.00–3.00 / ISO week | {cm['trades_per_week']:.3f} / wk ({cm['n_trades']} trades) | {targets_met['freq_2_3_per_wk']} |",
                f"| Net Sharpe | >= 1.40 | {cm['net_sharpe']:.4f} (Frozen 2025-26: {c_row['frozen_sharpe_25_26']:.4f}) | {targets_met['net_sharpe_ge_1_40']} |",
                f"| Max Drawdown | <= 12.0% | {cm['max_dd_pct']:.2f}% | {targets_met['max_dd_le_12pct']} |",
                f"| Positive Net Expectancy | > 0.0 bps | {cm['expectancy_bps']:.2f} bps | {targets_met['pos_expectancy']} |",
                f"| Positive at 1.5x Costs | SR > 0.0 | {c_row['sharpe_1_5x_cost']:.4f} | {targets_met['pos_at_1_5x_cost']} |",
                f"| Purged WF Positive Folds | >= 75.0% | {c_row['wf_pos_fold_pct']:.1f}% | {targets_met['wf_folds_ge_75pct']} |",
                "",
                "## Frequency by book",
                "ISO weeks include zero-entry and partial boundary weeks. These are funded lots, not transitions from flat.",
                "S1+S2 is a retrospective capacity-aware ablation. Its 2025–2026 results are not an untouched test.",
                pd.DataFrame([dict(book=label, weeks=len(series), entries=int(series.sum()),
                                  mean=round(series.mean(), 4), zero_weeks=int(series.eq(0).sum()),
                                  weeks_in_band=int(series.between(2, 3).sum()),
                                  mean_pass=detail_stats[label]["full"]["metrics"]["frequency_pass"])
                              for label, series in weekly_books.items()]).to_markdown(index=False),
                "",
                "## Robustness Checks Summary",
                f"- **Block Bootstrap 95% CI:** `[{c_row['boot_ci95_low']:.4f}, {c_row['boot_ci95_high']:.4f}]`",
                f"- **Deflated Sharpe Ratio (`N={n_total_trials}` trials):** `{c_row['dsr']:.4f}`",
                f"- **Matched Random-Entry Control (`{rand_bench['draws']}` draws):** Median SR `{rand_bench['median_sr']:.4f}`, p95 `{rand_bench['p95_sr']:.4f}`, empirical `p = {rand_p:.4f}`",
                f"- **Ex-Best-3 / Ex-Best-5 Trades Sharpe:** `{c_row['ex_best3_sharpe']:.4f}` / `{c_row['ex_best5_sharpe']:.4f}`",
                "- **Do Not Introduce ML Yet:** Simple causal hypotheses evaluated first cleanly; only proceed to ML ranking if simple economic alpha survives both random-entry benchmark and survivorship discount.",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    print(f"\n[Event Alpha] Done -> {verdict} ({n_pass}/{len(targets_met)} targets)")
    print(comparison_df[["strategy", "n_trades", "trades_per_wk", "full_net_sharpe", "frozen_sharpe_25_26", "max_dd_pct", "sharpe_1_5x_cost", "wf_pos_fold_pct", "dsr"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
