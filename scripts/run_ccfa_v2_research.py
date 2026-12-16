"""
CCFA V2 research run.

Reads the copied S3 snapshot under outputs/ccfa_v2/snapshot.
Does not open data/paper_trading.db and does not call AWS.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
import pandas as pd

import scripts.paper_trade_us_gulf as paper
from src.backtest.diagnostics import OverfittingDiagnostics
from src.config import BacktestConfig
from src.ccfa_strategy import CCFAStrategy
from src.ccfa_v2.config import COST_BPS, TICKERS
from src.ccfa_v2.diagnostics import summarize, walk_forward
from src.ccfa_v2.execution import evaluate_strategy
from src.ccfa_v2.features import build_features
from src.ccfa_v2.portfolio import combine_sleeves
from src.ccfa_v2.sleeves import (
    sleeve_a_fade,
    sleeve_b_friction,
    sleeve_c_silent,
    sleeve_d_normalization,
    static_book,
)

SNAP = ROOT / "outputs" / "ccfa_v2" / "snapshot"
OUT = ROOT / "reports" / "ccfa_v2"
BINS = [-np.inf, -1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0, np.inf]
BIN_LABELS = ["<-1.5", "-1.5:-1", "-1:-0.5", "-0.5:0", "0:0.5", "0.5:1", "1:1.5", "1.5:2", ">=2"]
BOOKS = {
    "FRO": {"FRO": 0.5, "STNG": 0.0, "USO": 0.0},
    "STNG": {"FRO": 0.0, "STNG": 0.5, "USO": 0.0},
    "USO": {"FRO": 0.0, "STNG": 0.0, "USO": 0.5},
    "fade_FRO_USO": {"FRO": 0.5, "STNG": 0.0, "USO": -0.5},
    "friction_FRO_STNG": {"FRO": 0.5, "STNG": 0.5, "USO": 0.0},
    "FRO_minus_STNG": {"FRO": 0.5, "STNG": -0.5, "USO": 0.0},
}


def _round_trip_cost(weights: dict[str, float]) -> float:
    return 2.0 * sum(abs(weights[t]) * COST_BPS[t] * 1e-4 for t in TICKERS)


def load_inputs() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    if not SNAP.exists():
        raise SystemExit(f"Missing snapshot at {SNAP}. Refusing to invent prices.")
    market = pd.read_csv(SNAP / "market_ohlcv_gulf.csv", index_col=0, parse_dates=True)
    market.index = pd.to_datetime(market.index).tz_localize(None).normalize()
    market = market[~market.index.duplicated(keep="last")].sort_index()
    panel = pd.read_parquet(SNAP / "osint_us_gulf_5y.parquet")
    panel.index = pd.to_datetime(panel.index).tz_localize(None).normalize()
    signals = pd.read_csv(SNAP / "paper_daily_signals.csv", parse_dates=["signal_date"])
    nav = pd.read_csv(SNAP / "paper_daily_nav.csv", parse_dates=["date"])
    return market, panel, signals, nav


def paper_scores(panel: pd.DataFrame, trading_index: pd.DatetimeIndex) -> pd.DataFrame:
    strat = CCFAStrategy(
        exog_panel=panel,
        z_window=60,
        news_fade_thresh=2.0,
        hold_bars=5,
        fusion_mode="buoy_only",
        strict_no_buoy_ffill=True,
        ais_min_periods=10,
    )
    keep = [c for c in panel.columns if c not in ("ais_avg_sog", "ais_dwell_count", "buoy_age_days")]
    exog = panel[keep].reindex(trading_index, method="ffill")
    if "buoy_age_days" in panel.columns:
        exog["buoy_age_days"] = panel["buoy_age_days"].reindex(trading_index)
    weather_z = strat._rolling_z(exog["weather_raw"], 60)
    news_z = strat._rolling_z(exog["article_count"], 60)
    phys_z = strat._compute_phys_z(exog, weather_z)
    buoy = pd.DataFrame({"buoy_phys_z": phys_z}, index=trading_index)
    news = pd.DataFrame({"news_z": news_z}, index=trading_index)
    scores = paper.compute_buoy_and_news_scores(buoy, news)
    scores["news_ok"] = news_z.reindex(scores.index).notna()
    scores["ovx_z"] = strat._rolling_z(exog["ovx"], 60).reindex(scores.index)
    return scores


def research_weights(panel: pd.DataFrame, trading_index: pd.DatetimeIndex, **overrides) -> pd.DataFrame:
    params = dict(
        exog_panel=panel,
        z_window=60,
        news_fade_thresh=2.0,
        hold_bars=5,
        fusion_mode="buoy_only",
        strict_no_buoy_ffill=True,
        ais_min_periods=10,
    )
    params.update(overrides)
    strat = CCFAStrategy(**params)
    prices = pd.DataFrame(1.0, index=trading_index, columns=list(TICKERS))
    return strat.generate_weights(prices)


def weights_from_walk(scores: pd.DataFrame) -> pd.DataFrame:
    rows = paper.walk_signals(scores)
    frame = pd.DataFrame(rows, columns=[
        "signal_date", "run_ts", "buoy", "stale", "news", "regime", "hold", "FRO", "STNG", "USO", "notes",
    ])
    frame["signal_date"] = pd.to_datetime(frame["signal_date"])
    return frame.set_index("signal_date")


def replay_against_snapshot(scores: pd.DataFrame, walked: pd.DataFrame, stored: pd.DataFrame, market: pd.DataFrame) -> dict:
    stored = stored.copy()
    stored["signal_date"] = pd.to_datetime(stored["signal_date"]).dt.normalize()
    stored = stored.drop_duplicates("signal_date").set_index("signal_date")
    common = walked.index.intersection(stored.index)
    regime_match = float((walked.loc[common, "regime"] == stored.loc[common, "regime"]).mean())
    weight_match = float(np.isclose(
        walked.loc[common, ["FRO", "STNG", "USO"]].to_numpy(dtype=float),
        stored.loc[common, ["target_w_FRO", "target_w_STNG", "target_w_USO"]].to_numpy(dtype=float),
        atol=1e-8,
    ).all(axis=1).mean())
    tmp = sqlite3.connect(":memory:")
    paper.init_db(tmp)
    tmp.executemany(
        """
        INSERT INTO daily_signals (
            signal_date, run_ts_utc, buoy_phys_z, buoy_staleness_days, news_z, regime,
            hold_bars_remaining, target_w_FRO, target_w_STNG, target_w_USO, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        paper.walk_signals(scores),
    )
    paper.settle_pending_bars(tmp, market)
    nav = pd.read_sql_query("SELECT date, nav, net_ret FROM daily_nav ORDER BY date", tmp)
    tmp.close()
    return {
        "common_days": int(len(common)),
        "regime_match": regime_match,
        "weight_match": weight_match,
        "replay_nav_rows": int(len(nav)),
        "replay_last_nav": float(nav["nav"].iloc[-1]) if len(nav) else float("nan"),
        "replay_last_date": str(nav["date"].iloc[-1]) if len(nav) else "",
    }


def horizon_return(opens: pd.DataFrame, horizon: int) -> pd.DataFrame:
    return opens.shift(-(1 + horizon)).div(opens.shift(-1)).sub(1.0)


def _nonoverlapping(dates: pd.DatetimeIndex, horizon: int) -> pd.DatetimeIndex:
    kept = []
    last = None
    for stamp in dates:
        if last is None or (stamp - last).days >= horizon:
            kept.append(stamp)
            last = stamp
    return pd.DatetimeIndex(kept)


def event_study(scores: pd.DataFrame, opens: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    news_bin = pd.cut(scores["news_z"], BINS, labels=BIN_LABELS)
    buoy_bin = pd.cut(scores["buoy_phys_z"], BINS, labels=BIN_LABELS)
    rows = []
    for horizon in (1, 2, 3, 5):
        fwd = horizon_return(opens, horizon)
        for book, weights in BOOKS.items():
            w = pd.Series(weights)
            gross = fwd.mul(w, axis=1).sum(axis=1)
            cost = _round_trip_cost(weights)
            net = gross - cost
            usable = net.dropna()
            for kind, key in (("news", news_bin), ("buoy", buoy_bin)):
                grouped = usable.groupby(key.reindex(usable.index), observed=True)
                for label, idx in grouped.groups.items():
                    sample = usable.loc[idx].dropna()
                    if sample.empty:
                        continue
                    independent = sample.loc[sample.index.intersection(_nonoverlapping(sample.index, horizon))]
                    rows.append({
                        "horizon": horizon,
                        "book": book,
                        "axis": kind,
                        "bin": str(label),
                        "n": int(len(sample)),
                        "n_independent": int(len(independent)),
                        "mean_gross": float(sample.mean() + cost),
                        "mean_net": float(sample.mean()),
                        "median_net": float(sample.median()),
                        "hit_rate": float((sample > 0).mean()),
                        "independent_mean_net": float(independent.mean()) if len(independent) else np.nan,
                    })
    study = pd.DataFrame(rows)
    fade_cost = _round_trip_cost(BOOKS["fade_FRO_USO"])
    gross = horizon_return(opens, 1).mul(pd.Series(BOOKS["fade_FRO_USO"]), axis=1).sum(axis=1)
    heat = pd.DataFrame({"net": gross - fade_cost, "news": news_bin, "buoy": buoy_bin}).dropna()
    table = heat.pivot_table(index="buoy", columns="news", values="net", aggfunc="mean", observed=True)
    counts = heat.pivot_table(index="buoy", columns="news", values="net", aggfunc="count", observed=True)
    table = table.reindex(index=BIN_LABELS, columns=BIN_LABELS)
    counts = counts.reindex(index=BIN_LABELS, columns=BIN_LABELS)
    heat_out = table.copy()
    heat_out.index.name = "buoy_bin"
    return study, heat_out.where(counts >= 15)


def run_book(name: str, weights: pd.DataFrame, opens: pd.DataFrame, cost_multiplier: float = 1.0, cost_bps=None) -> tuple[dict, pd.DataFrame]:
    path = evaluate_strategy(weights, opens, cost_multiplier=cost_multiplier, cost_bps=cost_bps)
    stats = summarize(path)
    stats["name"] = name
    stats["cost_multiplier"] = cost_multiplier
    return stats, path


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    market, panel, stored_signals, stored_nav = load_inputs()
    opens = market.rename(columns={f"open_{t}": t for t in TICKERS})[list(TICKERS)]
    scores = paper_scores(panel, opens.index)
    features = build_features(scores)
    walked = weights_from_walk(scores)
    audit = replay_against_snapshot(scores, walked, stored_signals, market)

    paper_w = walked[["FRO", "STNG", "USO"]]
    variants = {
        "A_production_hold5": paper_w,
        "B_static_hold1": static_book(features, hold=1),
        "C_static_hold2": static_book(features, hold=2),
        "D_adaptive_65_hold1": sleeve_a_fade(features, hold=1, percentile_col="news_percentile_65"),
        "E_adaptive_55_hold1": sleeve_a_fade(features, hold=1, percentile_col="news_percentile_55"),
        "sleeve_B_friction": sleeve_b_friction(features, hold=2),
        "sleeve_C_silent_1": sleeve_c_silent(features, hold=1),
        "sleeve_C_silent_2": sleeve_c_silent(features, hold=2),
        "sleeve_D_normalization": sleeve_d_normalization(features, hold=1),
    }
    variants["F_fade_plus_friction"] = combine_sleeves([
        variants["D_adaptive_65_hold1"], variants["sleeve_B_friction"],
    ])
    variants["G_fade_plus_silent"] = combine_sleeves([
        variants["D_adaptive_65_hold1"], variants["sleeve_C_silent_1"],
    ])

    # Sleeve admission for H uses only the first 60% of sessions.
    cut = int(len(opens) * 0.60)
    admitted = []
    for name in ("D_adaptive_65_hold1", "sleeve_B_friction", "sleeve_C_silent_1", "sleeve_D_normalization"):
        early_opens = opens.iloc[:cut]
        early_w = variants[name].reindex(early_opens.index).fillna(0.0)
        early_stats, _ = run_book(name, early_w, early_opens)
        if early_stats["expectancy"] > 0 and early_stats["entries"] >= 5:
            admitted.append(name)
    if admitted:
        variants["H_admitted_on_first_60pct"] = combine_sleeves([variants[n] for n in admitted])
    else:
        variants["H_admitted_on_first_60pct"] = paper_w * 0.0

    research_variants = {
        "research_default": {},
        "research_no_calm_filter": {"phys_calm_thresh": 99.0},
        "research_no_ovx_cap": {"ovx_cap_z": 99.0},
        "research_no_calm_no_ovx": {"phys_calm_thresh": 99.0, "ovx_cap_z": 99.0},
    }
    decomp_rows = []
    paths = {}
    trials = []
    for name, weights in variants.items():
        stats, path = run_book(name, weights, opens)
        stressed, _ = run_book(name, weights, opens, cost_multiplier=1.5)
        stats["sharpe_1_5x"] = stressed["sharpe_net"]
        stats["family"] = "v2_candidate"
        trials.append(stats)
        paths[name] = path
        folds = walk_forward(path, embargo=2)
        if not folds.empty:
            stats["positive_folds"] = float((folds["sharpe_net"] > 0).mean())
            folds.to_csv(OUT / f"folds_{name}.csv", index=False)
        else:
            stats["positive_folds"] = float("nan")
    for name, overrides in research_variants.items():
        weights = research_weights(panel, opens.index, **overrides)
        stats, path = run_book(name, weights, opens)
        uniform, _ = run_book(name, weights, opens, cost_bps={t: 10.0 for t in TICKERS})
        stats["sharpe_uniform_10bps"] = uniform["sharpe_net"]
        stats["family"] = "research_rule_decomposition"
        stats["sharpe_1_5x"] = float("nan")
        stats["positive_folds"] = float("nan")
        trials.append(stats)
        paths[name] = path
        decomp_rows.append(stats)

    paper_stats = next(row for row in trials if row["name"] == "A_production_hold5")
    paper_10, _ = run_book("paper_rules_10bps", paper_w, opens, cost_bps={t: 10.0 for t in TICKERS})

    study, heatmap = event_study(scores, opens)
    study.to_csv(OUT / "event_study.csv", index=False)
    heatmap.to_csv(OUT / "fade_heatmap_h1.csv")

    trial_df = pd.DataFrame(trials)
    trial_df.to_csv(OUT / "research_trials.csv", index=False)
    keep_cols = [
        "name", "sharpe_net", "sharpe_gross", "cagr", "max_drawdown", "entries_per_week",
        "annual_turnover", "annual_cost", "expectancy", "positive_folds", "sharpe_1_5x",
    ]
    comparison = trial_df[keep_cols].copy()
    comparison.to_csv(OUT / "STRATEGY_COMPARISON.csv", index=False)

    # Random-timing control for the sleeve the review asked about first.
    silent = paths["sleeve_C_silent_1"]
    rng = np.random.default_rng(11)
    entries = int(silent["entry_from_flat"].sum())
    random_sharpes = []
    base_w = variants["sleeve_C_silent_1"]
    hold_len = 1
    for _ in range(200):
        draw = pd.Series(False, index=opens.index)
        if entries:
            chosen = rng.choice(len(opens) - 3, size=min(entries, len(opens) - 3), replace=False)
            draw.iloc[chosen] = True
        random_w = pd.DataFrame(0.0, index=opens.index, columns=list(TICKERS))
        left = 0
        book = None
        for i, flag in enumerate(draw.to_numpy()):
            if left > 0:
                left -= 1
            elif flag:
                book = {"FRO": 0.5, "STNG": 0.5, "USO": 0.0}
                left = hold_len - 1
            else:
                book = {"FRO": 0.0, "STNG": 0.0, "USO": 0.0}
            for t, value in book.items():
                random_w.iloc[i, random_w.columns.get_loc(t)] = value
        random_sharpes.append(run_book("rand", random_w, opens)[0]["sharpe_net"])
    silent_sharpe = next(row["sharpe_net"] for row in trials if row["name"] == "sleeve_C_silent_1")
    random_p = float(np.mean(np.asarray(random_sharpes) >= silent_sharpe))

    dsr = OverfittingDiagnostics(BacktestConfig(frequency="B", periods_per_year=252)).deflated_sharpe_ratio(
        paths["A_production_hold5"]["net_return"],
        n_trials=len(trials),
    )

    _write_reports(
        audit=audit,
        stored_nav=stored_nav,
        scores=scores,
        study=study,
        heatmap=heatmap,
        trial_df=trial_df,
        paper_stats=paper_stats,
        paper_10=paper_10,
        decomp_rows=decomp_rows,
        admitted=admitted,
        random_p=random_p,
        dsr=dsr.deflated_sharpe_ratio,
        paths=paths,
        opens=opens,
    )
    print(f"Wrote reports to {OUT}")


def _fmt(frame: pd.DataFrame, cols: list[str]) -> str:
    show = frame[cols].copy()
    for col in cols:
        if not pd.api.types.is_numeric_dtype(show[col]):
            continue
        show[col] = show[col].map(lambda v: "" if pd.isna(v) else f"{v:.3f}")
    return show.to_string(index=False)


def _write_reports(**kw) -> None:
    audit = kw["audit"]
    paper_stats = kw["paper_stats"]
    trial_df = kw["trial_df"]
    study = kw["study"]
    lines = []
    lines.append("# Baseline audit")
    lines.append("")
    lines.append("`src/data/osint_data.py` is on this machine and is what the paper runner imports. It is not in commit `8368adb`. `outputs/` and `data/` are gitignored, so the OSINT panel and the price cache are not in the repository either.")
    lines.append("")
    lines.append("The replay below uses a copy of the live S3 panel and prices. It does not open `data/paper_trading.db`.")
    lines.append("")
    lines.append(f"- Sessions compared with the stored signal log: {audit['common_days']}")
    lines.append(f"- Regime match: {audit['regime_match']:.1%}")
    lines.append(f"- Weight match: {audit['weight_match']:.1%}")
    lines.append(f"- Isolated replay last NAV: ${audit['replay_last_nav']:,.2f} on {audit['replay_last_date']} ({audit['replay_nav_rows']} settled rows)")
    stored_last = kw["stored_nav"]["nav"].iloc[-1]
    lines.append(f"- Stored live NAV: ${stored_last:,.2f}")
    lines.append("")
    lines.append("Research `generate_weights` and the paper countdown are different rules. On the same prices and the same 25/5 bps cost, their Sharpes are:")
    lines.append("")
    lines.append("```")
    decomp = pd.DataFrame(kw["decomp_rows"])
    lines.append(_fmt(decomp, ["name", "sharpe_net", "sharpe_uniform_10bps", "entries_per_week", "max_drawdown"]))
    lines.append("```")
    lines.append("")
    lines.append(f"Paper rules at a flat 10 bps, same countdown, Sharpe {kw['paper_10']['sharpe_net']:.2f}. Paper rules at 25/5 bps, Sharpe {paper_stats['sharpe_net']:.2f}. The published 1.63 is the research backtest, not this countdown, so the gap is not a pure cost gap.")
    lines.append("")
    (OUT / "BASELINE_AUDIT.md").write_text("\n".join(lines) + "\n")

    fade = study[(study.book == "fade_FRO_USO") & (study.axis == "news") & (study.horizon == 1)]
    silent_bins = study[(study.book == "friction_FRO_STNG") & (study.axis == "buoy") & (study.horizon == 1)]
    event = ["# Signal event study", "", "Forward return is open[t+1+h] / open[t+1] - 1. Net subtracts one full round trip at 25/25/5 bps. Cells in the heatmap need at least 15 overlapping days.", "", "Headline fade, 1 session, by news bin:", "", "```", _fmt(fade, ["bin", "n", "n_independent", "mean_gross", "mean_net", "hit_rate"]), "```", "", "Long both tankers, 1 session, by buoy bin:", "", "```", _fmt(silent_bins, ["bin", "n", "n_independent", "mean_gross", "mean_net", "hit_rate"]), "```", "", "Fade heatmap (mean net, 1 session) is `fade_heatmap_h1.csv`. The full grid is `event_study.csv`.", ""]
    (OUT / "SIGNAL_EVENT_STUDY.md").write_text("\n".join(event) + "\n")

    adaptive = trial_df[trial_df["name"].isin(["A_production_hold5", "D_adaptive_65_hold1", "E_adaptive_55_hold1"])]
    (OUT / "ADAPTIVE_GATES_REPORT.md").write_text(
        "\n".join([
            "# Adaptive gates",
            "",
            "The 65th and 55th percentiles use the previous 126 sessions only. A missing news z-score stays missing.",
            "",
            "```",
            _fmt(adaptive, ["name", "sharpe_net", "entries_per_week", "expectancy", "max_drawdown", "sharpe_1_5x"]),
            "```",
            "",
        ])
    )
    sleeves = trial_df[trial_df["name"].str.startswith("sleeve_") | trial_df["name"].isin(["F_fade_plus_friction", "G_fade_plus_silent", "H_admitted_on_first_60pct"])]
    (OUT / "SLEEVE_ATTRIBUTION.md").write_text(
        "\n".join([
            "# Sleeve attribution",
            "",
            f"Sleeves admitted on the first 60% of sessions (positive expectancy, at least 5 entries): {kw['admitted'] or 'none'}.",
            "",
            "Sleeve D shorts the tankers. The result below is price PnL after the 25 bps slippage. It does not include borrow, locate, or dividends, so it is not an executable short.",
            "",
            f"Sleeve C versus 200 random 1-day tanker entries with the same entry count: share of random books with a Sharpe at least as high as Sleeve C is {kw['random_p']:.2f}.",
            "",
            "```",
            _fmt(sleeves, ["name", "sharpe_net", "entries_per_week", "expectancy", "max_drawdown", "annual_cost", "sharpe_1_5x"]),
            "```",
            "",
        ])
    )
    (OUT / "WALK_FORWARD_RESULTS.md").write_text(
        "\n".join([
            "# Walk-forward",
            "",
            "Four chronological folds of the already-observed 2024-2026 sample. Two embargo sessions are dropped at each fold boundary after the first. There is no untouched final test: this is the same history the current model was built on.",
            "",
            f"Deflated Sharpe of the production countdown, charging {len(trial_df)} trials: {kw['dsr']:.3f}.",
            "",
            "Per-fold files are `folds_*.csv` next to this note.",
            "",
        ])
    )
    cost_rows = trial_df[trial_df["family"] == "v2_candidate"][["name", "sharpe_net", "sharpe_1_5x", "annual_cost", "expectancy"]]
    (OUT / "COST_SENSITIVITY.md").write_text(
        "\n".join([
            "# Cost sensitivity",
            "",
            "A fade round trip is 30 bps. A friction round trip is 50 bps. `sharpe_1_5x` restates the same weights at 1.5 times those costs.",
            "",
            "```",
            _fmt(cost_rows, ["name", "sharpe_net", "sharpe_1_5x", "annual_cost", "expectancy"]),
            "```",
            "",
        ])
    )

    best = trial_df[trial_df["family"] == "v2_candidate"].sort_values("sharpe_net", ascending=False).iloc[0]
    hits_frequency = bool((trial_df["entries_per_week"] >= 2.0).any())
    hits_sharpe = bool(((trial_df["sharpe_net"] >= 1.40) & (trial_df["entries_per_week"] >= 2.0)).any())
    if hits_sharpe:
        decision = "SHADOW PAPER ONLY"
        why = "A candidate cleared the Sharpe and frequency targets on this already-seen sample. That is not a production promotion."
    elif best["sharpe_net"] >= 1.0 and best["entries_per_week"] >= 0.5:
        decision = "RESEARCH FURTHER"
        why = "Something kept a Sharpe near the current book, but not at 2-3 entries a week."
    else:
        decision = "RESEARCH FURTHER" if best["expectancy"] > 0 else "REJECT"
        why = "No candidate is both frequent and as strong as the current book after costs."
    (OUT / "V2_RECOMMENDATION.md").write_text(
        "\n".join([
            "# V2 recommendation",
            "",
            f"**{decision}**",
            "",
            why,
            "",
            f"Best net Sharpe in the predeclared set: `{best['name']}` at {best['sharpe_net']:.2f}, {best['entries_per_week']:.2f} entries per week, max drawdown {best['max_drawdown']:.1%}.",
            "",
            "The 2-3 entries per week target was not treated as a quota. No gate was lowered after seeing the result in order to hit it.",
            "",
            f"Frequency target met by any book: {hits_frequency}. Sharpe >= 1.40 and frequency together: {hits_sharpe}.",
            "",
        ])
    )
    _write_dashboard(kw["paths"], kw["opens"])


def _write_dashboard(paths: dict, opens: pd.DataFrame) -> None:
    try:
        import plotly.graph_objects as go
    except ImportError:
        (OUT / "dashboard.html").write_text("<p>Plotly is not installed.</p>")
        return
    fig = go.Figure()
    for name in ("A_production_hold5", "D_adaptive_65_hold1", "sleeve_C_silent_1", "G_fade_plus_silent"):
        if name not in paths:
            continue
        equity = paths[name]["equity"]
        fig.add_trace(go.Scatter(x=equity.index, y=equity, name=name, mode="lines"))
    fro = opens["FRO"]
    fro_eq = (fro.shift(-2) / fro.shift(-1) - 1.0).dropna()
    fro_eq = (1.0 + fro_eq).cumprod()
    fig.add_trace(go.Scatter(x=fro_eq.index, y=fro_eq, name="FRO next-open, no cost", mode="lines"))
    fig.update_layout(
        title="Equity of $1, next-open, 25/5 bps. Previously observed 2024-2026 sample.",
        xaxis_title="Decision date",
        yaxis_title="Equity (start = 1)",
        template="plotly_white",
    )
    fig.write_html(OUT / "dashboard.html", include_plotlyjs="cdn")


if __name__ == "__main__":
    main()
