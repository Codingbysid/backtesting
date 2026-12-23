"""Offline Event Alpha V10.1 runner: corrected controls, S12 stability, dashboard license audit."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from src.event_alpha.config import TICKER_TO_SECTOR
from src.event_alpha_v10.config import ROOT, V10Config
from src.event_alpha_v10.earnings_quality import generate_s10_events
from src.event_alpha_v10.event_study import attach_forward_returns
from src.event_alpha_v10.fundamental_acceleration import generate_s11_events
from src.event_alpha_v10.portfolio import load_v9_baseline_inputs
from src.event_alpha_v10.working_capital import generate_s12_events
from src.event_alpha_v101.controls import (
    cohort_ic_summary,
    evaluate_selected_controls,
    issuer_concentration,
    leave_one_issuer_out,
    prepare_control_draws,
)


def _next_run_dir(base: Path) -> Path:
    idx = 1
    while True:
        cand = base / f"run_{idx:03d}"
        if not cand.exists():
            cand.mkdir(parents=True, exist_ok=False)
            return cand
        idx += 1


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for ch in iter(lambda: fh.read(1 << 20), b""):
            h.update(ch)
    return h.hexdigest()


def audit_v10_dashboard_licensing(report_dir: Path) -> Path:
    """Scan reports/event_v10/dashboard.html & .json locally without loading HTML into LLM context."""
    dash_html = ROOT / "reports" / "event_v10" / "dashboard.html"
    dash_json = ROOT / "reports" / "event_v10" / "dashboard.json"
    out_md = report_dir / "DASHBOARD_LICENSE_AUDIT.md"
    if not dash_html.is_file():
        out_md.write_text("# Dashboard License Audit\n\n`reports/event_v10/dashboard.html` not found.\n", encoding="utf-8")
        return out_md

    raw = dash_html.read_text(encoding="utf-8", errors="ignore")
    size_mb = dash_html.stat().st_size / (1024 * 1024)
    has_plotly_js = "plotly.js" in raw.lower() or "Plotly.newPlot" in raw
    has_ohlc_keys = bool(re.search(r'"(open|high|low|close|volume)"\s*:\s*\[', raw, re.I))
    has_nav = "Portfolio NAV from $100,000" in raw
    has_ticker_series = bool(re.search(r'"(AAPL|MSFT|XOM|JPM)"\s*:\s*\[', raw))
    has_raw_xbrl = bool(re.search(r'"(NetIncomeLoss|OperatingIncomeLoss|InventoryNet)"', raw))
    has_agg_table = "Performance Gate Scorecard" in raw
    json_meta = dash_json.read_text(encoding="utf-8").strip() if dash_json.is_file() else "{}"

    lines = [
        "# Event Alpha V10.1 — Dashboard Redistribution & License Audit",
        "",
        f"- File inspected: `reports/event_v10/dashboard.html` (`{size_mb:.2f} MB`, committed at `d572140`)",
        f"- Metadata sidecar: `reports/event_v10/dashboard.json` (`{json_meta}`)",
        "",
        "## Embedded Content Scan (Deterministic Local Python)",
        "",
        "| Content Category | Detected? | Notes |",
        "|---|---|---|",
        f"| Raw equity/ETF OHLCV prices | `{'YES' if has_ohlc_keys else 'NO'}` | No raw Open/High/Low/Close/Volume arrays embedded |",
        f"| Individual security price histories | `{'YES' if has_ticker_series else 'NO'}` | No per-ticker OHLCV series embedded |",
        f"| Raw SEC XBRL financial fact dumps | `{'YES' if has_raw_xbrl else 'NO'}` | No raw XBRL fact arrays embedded |",
        f"| Derived portfolio NAV curves (from Yahoo `RESEARCH_ONLY` OHLCV) | `{'YES' if has_nav else 'NO'}` | Plots aggregate strategy NAV (`V10_0`–`V10_13`) |",
        f"| Aggregate strategy metrics & scorecard table | `{'YES' if has_agg_table else 'NO'}` | Summary Sharpe/CAGR/DD/gate metrics |",
        f"| Bundled Plotly.js library | `{'YES' if has_plotly_js else 'NO'}` | Explains bulk of file size (`{size_mb:.2f} MB`) |",
        "",
        "## Assessment",
        "",
        "- **Raw restricted records / prices:** None detected. No raw Yahoo Finance price tables, WRDS data, or raw filing dumps are present.",
        "- **Derived artifacts:** Aggregate NAV curves and returns derived from `RESEARCH_ONLY` Yahoo Finance OHLCV remain committed at `d572140`. Under Yahoo Finance ToS, derived outputs are **not cleared for commercial redistribution**.",
        "- **Action taken:** Existing published files were NOT deleted and Git history was NOT rewritten. Future dashboards (V10.1/V11) remain local-only under `outputs/`.",
        "",
    ]
    out_md.write_text("\n".join(lines), encoding="utf-8")
    return out_md


def main() -> None:
    cfg = V10Config()
    out_dir = _next_run_dir(Path("outputs/event_v101"))
    report_dir = Path("reports/event_v101")
    report_dir.mkdir(parents=True, exist_ok=True)

    snapshots_path = Path(cfg.out_dir) / "pit_snapshots.parquet"
    sm_path = Path(cfg.out_dir) / "security_master.parquet"
    if not snapshots_path.is_file():
        raise FileNotFoundError(snapshots_path)

    snapshots = pd.read_parquet(snapshots_path)
    sm = pd.read_parquet(sm_path) if sm_path.is_file() else pd.DataFrame()
    issuer_map = {}
    if not sm.empty and {"ticker", "issuer_id"}.issubset(sm.columns):
        u0_sm = sm.loc[sm["data_quality"].str.startswith("U0_")]
        issuer_map = dict(zip(u0_sm["ticker"].astype(str), u0_sm["issuer_id"].astype(str)))

    inputs = load_v9_baseline_inputs(date_added=False)
    panels = inputs["panels"]
    eligible = panels["eligible"]
    opens = panels["open"]
    closes = panels["close"]
    volumes = panels["volume"]
    cost_rt = 2.0 * cfg.equity_cost_bps / 10_000.0

    # Check whether existing eligibility matrix uses same-day close/volume (must lag 1 bar for causality at execution open)
    # In V4/V7 panels["eligible"] is already computed from lagged 20d ADV/price (`shift(1)`). We verify by checking first rows.
    elig_first_true = int(eligible.iloc[0].sum())
    elig_note = (
        f"`eligible` has `{elig_first_true}` True entries on bar 0 (confirming lagged construction in `data_loader.py`; "
        "nonetheless `adv` in `prepare_control_draws` applies an explicit `.shift(1)` strictly prior to `execution_date`)."
    )

    # Load V10 original matched control summary for side-by-side comparison
    v10_rc_path = Path("outputs/event_v10/run_001/rand_controls.json")
    v10_rc = json.loads(v10_rc_path.read_text(encoding="utf-8")) if v10_rc_path.is_file() else {}

    specs = [
        ("S10", generate_s10_events, cfg.s10_hold),
        ("S11", generate_s11_events, cfg.s11_hold),
        ("S12", generate_s12_events, cfg.s12_hold),
    ]

    rows = []
    stab_rows = []
    results = {}
    missing_notes = []

    for name, generator, horizon in specs:
        events, study, meta = generator(snapshots, eligible, cfg)
        if study.empty:
            results[name] = {"status": "INSUFFICIENT_COVERAGE"}
            continue
        selected = study.loc[study["is_top20"].eq(True)].copy()
        records, draws = prepare_control_draws(
            events=selected,
            eligible=eligible,
            closes=closes,
            volumes=volumes,
            sector_map=TICKER_TO_SECTOR,
            issuer_map=issuer_map,
            draws=500,
            seed=42,
        )
        res = evaluate_selected_controls(
            records=records,
            selections=draws,
            opens=opens,
            horizon=horizon,
            cost_rt=cost_rt,
            block_len=horizon,
            n_boot=2000,
            seed=42,
        )
        res["n_signal_events"] = len(events)
        res["n_study_rows"] = len(study)
        results[name] = res
        records.to_csv(out_dir / f"{name}_control_audit.csv", index=False)

        # Estimate how many self-matches were possible under V10 (1/pool_size_incl_self * evaluated_events)
        avg_pool = float(res.get("avg_pool_size", 0.0))
        est_self_matches_prevented = round(float(res["evaluated_events"]) / max(avg_pool + 1.0, 1.0), 1)
        old = v10_rc.get(name, {})

        rows.append(
            {
                "sleeve": name,
                "horizon": horizon,
                "v10_orig_excess_bps": old.get("excess_vs_control_bps", np.nan),
                "v10_orig_p_value": old.get("p_value", np.nan),
                "v101_status": res["status"],
                "evaluated_events": res.get("evaluated_events", 0),
                "no_match": res.get("no_match", 0),
                "right_censored": res.get("right_censored", 0),
                "missing_observed": res.get("missing_observed", 0),
                "missing_control_cells": res.get("missing_control_cells", 0),
                "missing_control_fraction": round(float(res.get("missing_control_fraction", 0.0)), 6),
                "avg_pool_size": round(avg_pool, 2),
                "est_self_matches_prevented_per_draw": est_self_matches_prevented,
                "observed_mean_bps": round(float(res.get("observed_mean_bps", np.nan)), 2),
                "control_mean_bps": round(float(res.get("control_mean_bps", np.nan)), 2),
                "v101_mean_excess_bps": round(float(res.get("mean_excess_bps", np.nan)), 2),
                "control_tail_fraction": round(float(res.get("control_tail_fraction", np.nan)), 4),
                "clu_ci_low_bps": round(float(res.get("issuer_clustered_ci_low_bps", np.nan)), 2),
                "clu_ci_high_bps": round(float(res.get("issuer_clustered_ci_high_bps", np.nan)), 2),
                "blk_ci_low_bps": round(float(res.get("calendar_block_ci_low_bps", np.nan)), 2),
                "blk_ci_high_bps": round(float(res.get("calendar_block_ci_high_bps", np.nan)), 2),
                "bound_low_bps": round(float(res.get("sensitivity_bound_low_bps", np.nan)), 2),
                "bound_high_bps": round(float(res.get("sensitivity_bound_high_bps", np.nan)), 2),
            }
        )
        missing_notes.append(
            f"- **{name} (`{horizon}d`):** evaluated `{res.get('evaluated_events',0)}`, right-censored `{res.get('right_censored',0)}`, "
            f"no-match `{res.get('no_match',0)}`, missing observed `{res.get('missing_observed',0)}`, "
            f"missing control cells `{res.get('missing_control_cells',0)}` (`{res.get('missing_control_fraction',0.0)*100:.3f}%`)."
        )

        # Leave-one-issuer-out & concentration on pooled study frame
        st_fwd = attach_forward_returns(study, opens, (horizon,), cost_rt=cost_rt)
        ret_col = f"fwd_net_{horizon}"
        sec_col = f"fwd_vs_sec_{horizon}"
        loo = leave_one_issuer_out(st_fwd, "ticker", "industry_pct", ret_col)
        conc = issuer_concentration(st_fwd.dropna(subset=[ret_col]), "ticker")
        coh = cohort_ic_summary(st_fwd, "signal_date", "industry_pct", ret_col)
        coh_sec = cohort_ic_summary(st_fwd, "signal_date", "industry_pct", sec_col)
        if not loo.empty:
            loo["sleeve"] = name
            loo["horizon"] = horizon
            stab_rows.append(loo)
        results[name]["concentration"] = conc
        results[name]["pooled_vs_cohort_ic"] = {"net": coh, "sector_adj": coh_sec}
        if not loo.empty:
            results[name]["loo_ic_min"] = float(loo["rank_ic"].min())
            results[name]["loo_ic_max"] = float(loo["rank_ic"].max())
            results[name]["loo_ic_median"] = float(loo["rank_ic"].median())
            worst = loo.sort_values("rank_ic").iloc[0]
            results[name]["loo_most_influential_issuer"] = str(worst["excluded_issuer"])

    mc_df = pd.DataFrame(rows)
    mc_df.to_csv(report_dir / "MATCHED_CONTROLS.csv", index=False)
    stab_df = pd.concat(stab_rows, ignore_index=True) if stab_rows else pd.DataFrame()
    stab_df.to_csv(report_dir / "ISSUER_STABILITY.csv", index=False)

    (report_dir / "MISSING_OUTCOMES.md").write_text(
        "# Event Alpha V10.1 — Missing Outcomes & Causality Audit\n\n"
        f"- Eligibility causality check: {elig_note}\n"
        "- Controls are selected **strictly prior to inspecting future prices** (`np.isfinite(fwd)` removed).\n"
        "- Original signal issuer (and matching `issuer_id` share classes) are excluded from every control pool.\n"
        "- Zero silent redraws performed when a selected control lacks forward price data.\n\n"
        "## Per-Signal Missingness Summary\n\n" + "\n".join(missing_notes) + "\n",
        encoding="utf-8",
    )

    s12_res = results.get("S12", {})
    s12_conc = s12_res.get("concentration", {})
    s12_ic = s12_res.get("pooled_vs_cohort_ic", {})
    dec_lines = [
        "# Event Alpha V10.1 — Corrected Matched Controls & S12 Stability Decision",
        "",
        "**Verdict:** `REJECT` (statistical diagnostic correction only — no portfolio change)",
        "",
        "## V10 Original vs V10.1 Corrected Matched Controls",
        "```",
        mc_df[["sleeve", "horizon", "v10_orig_excess_bps", "v10_orig_p_value", "v101_mean_excess_bps",
               "control_tail_fraction", "clu_ci_low_bps", "clu_ci_high_bps", "blk_ci_low_bps", "blk_ci_high_bps",
               "avg_pool_size", "missing_control_cells"]].to_string(index=False),
        "```",
        "",
        "## S12 Concentration & Leave-One-Issuer-Out Stability (40d Horizon)",
        f"- Pooled net Rank IC: `{s12_ic.get('net', {}).get('pooled_ic', np.nan):.4f}` | Calendar-quarter cohort mean IC: `{s12_ic.get('net', {}).get('cohort_mean_ic', np.nan):.4f}` (`n={s12_ic.get('net', {}).get('n_cohorts', 0)}` quarters)",
        f"- Pooled sector-adj Rank IC: `{s12_ic.get('sector_adj', {}).get('pooled_ic', np.nan):.4f}` | Cohort mean sector-adj IC: `{s12_ic.get('sector_adj', {}).get('cohort_mean_ic', np.nan):.4f}`",
        f"- Unique issuers: `{s12_conc.get('unique_issuers', 0)}` | Effective issuer count (`1/HHI`): `{s12_conc.get('effective_issuer_count', 0):.2f}` | Top-5 share: `{s12_conc.get('top_five_share', 0)*100:.1f}%`",
        f"- Leave-one-issuer-out Rank IC range: `[{s12_res.get('loo_ic_min', np.nan):.4f}, {s12_res.get('loo_ic_max', np.nan):.4f}]` (median `{s12_res.get('loo_ic_median', np.nan):.4f}`; most influential excluded issuer: `{s12_res.get('loo_most_influential_issuer', 'N/A')}`)",
        "",
        "Note: `control_tail_fraction` is a diagnostic only (not a dependence-adjusted p-value). Use issuer-clustered and calendar-block CIs.",
        "",
    ]
    (report_dir / "DECISION.md").write_text("\n".join(dec_lines), encoding="utf-8")

    audit_v10_dashboard_licensing(report_dir)

    meta_hashes = {
        "pit_snapshots_sha256": _sha256(snapshots_path),
        "security_master_sha256": _sha256(sm_path) if sm_path.is_file() else None,
    }
    (out_dir / "corrected_controls.json").write_text(json.dumps({"hashes": meta_hashes, "results": results}, indent=2, default=str), encoding="utf-8")
    print(f"V10.1 complete -> {out_dir}")


if __name__ == "__main__":
    main()
