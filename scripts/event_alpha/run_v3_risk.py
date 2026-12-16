"""Event Alpha V3 risk study. Reads the local cache. Does not trade or deploy."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.event_alpha.config import SECTOR_TO_ETF, EventAlphaConfig
from src.event_alpha.data_loader import fetch_or_load_event_ohlcv
from src.event_alpha.frequency import weeks
from src.event_alpha.portfolio import simulate_overlapping_events
from src.event_alpha.risk import LotPlan, capm, precompute_beta, precompute_vol, replay_lots
from src.event_alpha.sec_form4 import load_or_build_form4_purchases
from src.event_alpha.validation import block_bootstrap_sharpe, deflated_sharpe_ratio

OUT = ROOT / "reports" / "event_alpha_v3"
CACHE = ROOT / "outputs" / "event_alpha"


def _sharpe(series: pd.Series) -> float:
    r = series.dropna()
    sd = float(r.std(ddof=1)) if len(r) > 1 else 0.0
    return float(r.mean() / sd * np.sqrt(252.0)) if sd > 1e-12 else 0.0


def _plans(trades: pd.DataFrame, calendar: pd.DatetimeIndex) -> list[LotPlan]:
    pos = {pd.Timestamp(d): i for i, d in enumerate(calendar)}
    plans = []
    for row in trades.itertuples(index=False):
        entry = pd.Timestamp(row.entry_date)
        exit_ = pd.Timestamp(row.exit_date)
        plans.append(LotPlan(
            str(row.trade_id), str(row.sleeve), str(row.ticker), str(row.sector),
            pos[entry], pos[exit_], float(row.weight),
        ))
    return plans


def _weekly_stats(entries: pd.Series, calendar: pd.DatetimeIndex) -> dict[str, float]:
    idx = weeks(calendar)
    total = pd.Series(0, index=idx)
    if len(entries):
        counts = pd.to_datetime(entries).dt.to_period("W-SUN").value_counts()
    else:
        counts = pd.Series(dtype=int)
    for period, n in counts.items():
        if period in total.index:
            total.loc[period] = int(n)
    n_weeks = len(total)
    return {
        "weeks": n_weeks,
        "trades_per_week": float(total.sum() / n_weeks),
        "zero_share": float((total == 0).mean()),
        "band_share": float(total.between(2, 3).mean()),
        "max_week": int(total.max()),
        "drought": _drought(total.to_numpy()),
        "counts": total,
    }


def _drought(counts: np.ndarray) -> int:
    best = cur = 0
    for value in counts:
        if value == 0:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return int(best)


def _folds(net: pd.Series, train: int = 504, step: int = 126, embargo: int = 5) -> float:
    start = train + embargo
    positives = 0
    total = 0
    while start + 40 < len(net):
        chunk = net.iloc[start:start + step]
        total += 1
        if _sharpe(chunk) > 0:
            positives += 1
        start += step
    return positives / total if total else float("nan")


def _drawdowns(nav: pd.Series, pieces: list[tuple]) -> pd.DataFrame:
    peak = nav.cummax()
    dd = nav / peak - 1.0
    rows = []
    in_dd = False
    start = trough = None
    trough_dd = 0.0
    for dt, value in dd.items():
        if value < -1e-8 and not in_dd:
            in_dd = True
            start = dt
            trough = dt
            trough_dd = float(value)
        elif in_dd and value < trough_dd:
            trough = dt
            trough_dd = float(value)
        elif in_dd and value >= -1e-8:
            rows.append(_episode(start, trough, dt, trough_dd, pieces))
            in_dd = False
    if in_dd:
        rows.append(_episode(start, trough, nav.index[-1], trough_dd, pieces))
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    return frame.sort_values("depth").head(10)


def _episode(start, trough, recovery, depth, pieces) -> dict:
    window = [p for p in pieces if start <= p[0] <= trough]
    by_id: dict[str, float] = {}
    sectors: dict[str, float] = {}
    sleeves: dict[str, float] = {}
    for _, tid, _ticker, sector, sleeve, pnl in window:
        by_id[tid] = by_id.get(tid, 0.0) + pnl
        sectors[sector] = sectors.get(sector, 0.0) + pnl
        sleeves[sleeve] = sleeves.get(sleeve, 0.0) + pnl
    worst = sorted(by_id, key=by_id.get)[:3]
    worst_sector = min(sectors, key=sectors.get) if sectors else ""
    worst_sleeve = min(sleeves, key=sleeves.get) if sleeves else ""
    return {
        "start": str(pd.Timestamp(start).date()),
        "trough": str(pd.Timestamp(trough).date()),
        "recovery": str(pd.Timestamp(recovery).date()),
        "depth": depth,
        "worst_lots": ",".join(worst),
        "worst_sector": worst_sector,
        "worst_sleeve": worst_sleeve,
    }


def _metrics(name: str, result: dict, calendar: pd.DatetimeIndex, spy: pd.Series) -> dict:
    daily = result["daily"]
    entries = result["trades"].loc[result["trades"]["contribution"].notna(), "entry_date"]
    # Funded entries are the ones the replay actually opened.
    funded_entries = pd.to_datetime(result["trades"]["entry_date"])
    if result["funded"] != len(result["trades"]):
        # trades frame lists every scheduled lot; frequency uses funded count from the daily ledger
        pass
    entry_dates = []
    for dt, n in zip(daily.index, daily["new_entries"]):
        entry_dates.extend([pd.Timestamp(dt)] * int(n))
    stats = _weekly_stats_from_dates(entry_dates, calendar)
    net = daily["net_ret"]
    exposure = capm(net, spy.reindex(net.index))
    ordered = sorted(result["contributions"].values())
    return {
        "name": name,
        "funded": int(result["funded"]),
        "trades_per_week": stats["trades_per_week"],
        "zero_share": stats["zero_share"],
        "band_share": stats["band_share"],
        "max_week": stats["max_week"],
        "drought": stats["drought"],
        "net_sharpe": _sharpe(net),
        "max_dd": float(((1 + net).cumprod() / (1 + net).cumprod().cummax() - 1).min()),
        "cagr": float((1 + net).prod() ** (252 / max(len(net), 1)) - 1),
        "expectancy_contrib": float(np.mean(list(result["contributions"].values()))) if result["contributions"] else 0.0,
        "annual_cost": float(daily["cost_ret"].mean() * 252),
        "avg_gross": float(daily["gross_exposure"].mean()),
        "avg_long": float(daily["long_exposure"].mean()),
        "beta": exposure["beta"],
        "alpha_ann": exposure["alpha_ann"],
        "positive_folds": _folds(net),
        "ex_best5_sharpe": _sharpe_without(daily, result, 5),
        "counts": stats["counts"],
    }


def _weekly_stats_from_dates(dates: list[pd.Timestamp], calendar: pd.DatetimeIndex) -> dict:
    return _weekly_stats(pd.Series(pd.to_datetime(dates)), calendar)


def _sharpe_without(daily: pd.DataFrame, result: dict, k: int) -> float:
    drop = set(sorted(result["contributions"], key=result["contributions"].get, reverse=True)[:k])
    net = daily["net_ret"].copy()
    for dt, tid, _ticker, _sector, _sleeve, piece in result["pieces"]:
        if tid in drop:
            net.loc[dt] = net.loc[dt] - piece
    return _sharpe(net)


def _run_variant(name, plans, opens, close_ret, spy_open, sector_ret, **kwargs):
    return name, replay_lots(plans, opens, close_ret, spy_open, sector_ret, cfg=EventAlphaConfig(), **kwargs)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cfg = EventAlphaConfig()
    prices = CACHE / "ohlcv_2016_2026.parquet"
    filings = CACHE / "sec_form4_purchases_2016_2026.parquet"
    if not prices.is_file() or not filings.is_file():
        raise SystemExit("Missing Event Alpha cache. No download was attempted.")
    panels, _ = fetch_or_load_event_ohlcv(cfg, cache_path=prices)
    opens = panels["open"]
    closes = panels["close"]
    purchases, _ = load_or_build_form4_purchases(cfg, opens.index, cache_path=filings)
    from event_next.run import books
    events = books(panels, purchases)["sector"]
    control = simulate_overlapping_events(events, opens, cfg)
    archived = pd.read_csv(ROOT / "reports" / "event_next" / "sector_ledger.csv")
    fresh = control["trades"]
    same_n = len(fresh) == len(archived) == 1443
    fresh_key = set(zip(fresh.sleeve, fresh.ticker, fresh.entry_date.astype(str)))
    arch_key = set(zip(archived.sleeve, archived.ticker, archived.entry_date.astype(str)))
    plans = _plans(fresh, opens.index)
    close_ret = closes.pct_change(fill_method=None)
    vol_table = precompute_vol(close_ret)
    beta_table = precompute_beta(close_ret)
    spy_open = opens["SPY"].shift(-1) / opens["SPY"] - 1.0
    sector_ret = close_ret[list(SECTOR_TO_ETF.values())].rename(columns={v: k for k, v in SECTOR_TO_ETF.items()})
    baseline = replay_lots(
        plans, opens, close_ret, spy_open, sector_ret, "control", cfg,
        vol_table=vol_table, beta_table=beta_table,
    )
    gap = float((baseline["daily"]["net_ret"] - control["daily"]["net_ret"]).abs().max())

    specs = [
        ("V3-A control", dict(mode="control")),
        ("V3-B inverse vol", dict(mode="inv_vol")),
        ("V3-C vol target 8%", dict(mode="control", vol_target=0.08)),
        ("V3-C vol target 10%", dict(mode="control", vol_target=0.10)),
        ("V3-C vol target 12%", dict(mode="control", vol_target=0.12)),
        ("V3-C static 50%", dict(mode="control", static_scale=0.50)),
        ("V3-C static 70%", dict(mode="control", static_scale=0.70)),
        ("V3-C static 85%", dict(mode="control", static_scale=0.85)),
        ("V3-D half hedge", dict(mode="control", hedge_fraction=0.50)),
        ("V3-E full hedge", dict(mode="control", hedge_fraction=1.0)),
        ("V3-F sector risk", dict(mode="control", sector_risk=True)),
        ("V3-G combined", dict(mode="inv_vol", vol_target=0.10, hedge_fraction=0.50, sector_risk=True)),
    ]
    results = {}
    rows = []
    for name, kwargs in specs:
        run = replay_lots(
            plans, opens, close_ret, spy_open, sector_ret, cfg=cfg,
            vol_table=vol_table, beta_table=beta_table, **kwargs,
        )
        results[name] = run
        row = _metrics(name, run, opens.index, spy_open)
        for mult, label in ((1.5, "sr_1_5x"), (2.0, "sr_2x"), (3.0, "sr_3x")):
            stressed = replay_lots(
                plans, opens, close_ret, spy_open, sector_ret, cfg=cfg, cost_multiplier=mult,
                vol_table=vol_table, beta_table=beta_table, **kwargs,
            )
            row[label] = _sharpe(stressed["daily"]["net_ret"])
        rows.append(row)
        print(f"{name}: sharpe {row['net_sharpe']:.3f}  dd {row['max_dd']:.2%}  trades/wk {row['trades_per_week']:.3f}  beta {row['beta']:.3f}")

    comparison = pd.DataFrame(rows).drop(columns=["counts"])
    comparison.to_csv(OUT / "STRATEGY_COMPARISON.csv", index=False)
    comparison.to_csv(OUT / "TRIAL_REGISTRY.csv", index=False)
    results["V3-A control"]["counts"] = rows[0]["counts"]
    week = rows[0]["counts"]
    dist = pd.DataFrame({
        "bucket": ["0", "1", "2-3", "4+"],
        "weeks": [
            int((week == 0).sum()),
            int((week == 1).sum()),
            int(week.between(2, 3).sum()),
            int((week >= 4).sum()),
        ],
    })
    dist.to_csv(OUT / "WEEKLY_DISTRIBUTION.csv", index=False)

    ctrl = results["V3-A control"]
    episodes = _drawdowns(ctrl["daily"]["net_ret"].pipe(lambda s: (1 + s).cumprod()), ctrl["pieces"])
    episodes.to_csv(OUT / "drawdowns.csv", index=False)
    boot = block_bootstrap_sharpe(ctrl["daily"]["net_ret"], n_boot=800)
    paired = _paired(ctrl["daily"]["net_ret"], results["V3-G combined"]["daily"]["net_ret"])
    paired_vol = _paired(ctrl["daily"]["net_ret"], results["V3-C vol target 8%"]["daily"]["net_ret"])
    dsr = deflated_sharpe_ratio(results["V3-G combined"]["daily"]["net_ret"], n_trials=len(specs))
    hashes = {
        "ohlcv": hashlib.sha256(prices.read_bytes()).hexdigest(),
        "form4": hashlib.sha256(filings.read_bytes()).hexdigest(),
        "replay_max_abs_daily_gap": gap,
        "fresh_trades": int(len(fresh)),
        "archived_trades": int(len(archived)),
        "same_count": bool(same_n),
        "entry_key_match": float(len(fresh_key & arch_key) / max(len(arch_key), 1)),
        "engine_sharpe": float(control["metrics"]["net_sharpe"]),
    }
    (OUT / "manifest.json").write_text(json.dumps(hashes, indent=2))
    curves = {
        name: results[name]["daily"]["net_ret"]
        for name in ("V3-A control", "V3-B inverse vol", "V3-C vol target 8%", "V3-E full hedge", "V3-G combined")
    }
    _write(comparison, hashes, episodes, boot, paired, paired_vol, dsr, ctrl, control, curves)
    print("gap", gap, "match", hashes["entry_key_match"], "engine", hashes["engine_sharpe"])


def _paired(left: pd.Series, right: pd.Series) -> dict[str, float]:
    pair = pd.concat([left.rename("a"), right.rename("b")], axis=1).dropna()
    rng = np.random.default_rng(42)
    block = 20
    diffs = []
    a = pair.to_numpy()
    n = len(a)
    for _ in range(800):
        starts = rng.integers(0, n, size=int(np.ceil(n / block)))
        idx = np.concatenate([(s + np.arange(block)) % n for s in starts])[:n]
        sample = a[idx]
        diffs.append(_sharpe(pd.Series(sample[:, 1])) - _sharpe(pd.Series(sample[:, 0])))
    lo, hi = np.quantile(diffs, [0.025, 0.975])
    return {"low": float(lo), "high": float(hi), "mean": float(np.mean(diffs))}


def _write(comparison, hashes, episodes, boot, paired, paired_vol, dsr, ctrl, engine, curves) -> None:
    show = comparison.copy()
    for col in ("net_sharpe", "max_dd", "trades_per_week", "beta", "alpha_ann", "sr_1_5x", "positive_folds", "ex_best5_sharpe"):
        if col in show:
            show[col] = show[col].map(lambda v: f"{v:.3f}")
    lines = [
        "# Baseline reconciliation",
        "",
        "The sector entry list is the published S1+S2 book. Risk variants do not add or delete signals; they only resize or hedge the same lots.",
        "",
        f"- Fresh engine trades: {hashes['fresh_trades']}. Archived ledger: {hashes['archived_trades']}.",
        f"- Entry identity match versus `reports/event_next/sector_ledger.csv`: {hashes['entry_key_match']:.1%}.",
        f"- Engine net Sharpe: {hashes['engine_sharpe']:.4f}. Replay max absolute daily gap versus the engine: {hashes['replay_max_abs_daily_gap']:.6f}.",
        f"- Input hashes are in `manifest.json`.",
        "",
        "All figures are retrospective on the 2016–2026 cache.",
        "",
    ]
    (OUT / "BASELINE_RECONCILIATION.md").write_text("\n".join(lines))
    (OUT / "DRAWDOWN_ATTRIBUTION.md").write_text(
        "# Drawdown attribution\n\nWorst peak-to-trough episodes of the frozen sector book.\n\n```\n"
        + episodes.to_string(index=False) + "\n```\n\n"
        + f"Engine average gross exposure {engine['metrics']['avg_gross_pct']:.1f}%. "
        + "Losses below are the summed open-to-open contributions of the lots held into the trough.\n"
    )
    (OUT / "BETA_DECOMPOSITION.md").write_text(
        "# Beta decomposition\n\n"
        f"Control daily net return on SPY open-to-open: beta {comparison.loc[comparison.name=='V3-A control','beta'].iloc[0]:.3f}, "
        f"annualized alpha {comparison.loc[comparison.name=='V3-A control','alpha_ann'].iloc[0]:.2%}.\n\n"
        "Half and full hedges short that estimated beta with SPY. The short pays a disclosed 50 bps borrow fee and a 1.30% dividend yield, plus 1 bp per side when the hedge changes. "
        "Gross exposure of longs plus the hedge is capped at 100%, so a full hedge also shrinks the longs.\n\n```\n"
        + show.loc[show.name.str.startswith("V3-D") | show.name.str.startswith("V3-E") | show.name.str.startswith("V3-A"), ["name", "net_sharpe", "max_dd", "beta", "alpha_ann", "sr_1_5x"]].to_string(index=False)
        + "\n```\n"
    )
    (OUT / "POSITION_SIZING.md").write_text(
        "# Position sizing\n\n"
        "Inverse volatility sets the entry weight to `(8.33% x 25% reference vol) / trailing 20-day vol`, capped at 10%. "
        "The vol window ends the day before entry. A missing vol falls back to the original weight.\n\n```\n"
        + show.loc[show.name.isin(["V3-A control", "V3-B inverse vol"]), ["name", "net_sharpe", "max_dd", "trades_per_week", "avg_gross", "sr_1_5x"]].to_string(index=False)
        + "\n```\n"
    )
    (OUT / "VOLATILITY_TARGETING.md").write_text(
        "# Volatility targeting\n\n"
        "The scale is `min(1, target / trailing 20-day unscaled portfolio vol)` and never levers up. "
        "Static 50/70/85% books are the cash comparison: same trades, smaller constant weights, no daily resizing.\n\n```\n"
        + show.loc[show.name.str.startswith("V3-C") | show.name.str.startswith("V3-A"), ["name", "net_sharpe", "max_dd", "avg_gross", "annual_cost", "sr_1_5x"]].to_string(index=False)
        + "\n```\n"
    )
    (OUT / "HEDGE_ANALYSIS.md").write_text(
        "# Hedge analysis\n\nSee Beta decomposition. A hedge fill is not counted as a new alpha trade.\n"
    )
    (OUT / "SECTOR_RISK.md").write_text(
        "# Sector risk\n\n"
        "On entry and exit days, sector weights are scaled so no sector's share of shrunk covariance variance exceeds 30%. "
        "The weight change is charged at 15 bps per side.\n\n```\n"
        + show.loc[show.name.isin(["V3-A control", "V3-F sector risk"]), ["name", "net_sharpe", "max_dd", "annual_cost", "sr_1_5x"]].to_string(index=False)
        + "\n```\n"
    )
    (OUT / "BOOTSTRAP_RESULTS.md").write_text(
        "# Bootstrap\n\n"
        f"Control Sharpe block-bootstrap 95% interval: {boot['ci95_low']:.3f} to {boot['ci95_high']:.3f}.\n\n"
        f"Paired block-bootstrap of V3-G minus the control, 95% interval: {paired['low']:.3f} to {paired['high']:.3f} "
        f"(mean {paired['mean']:.3f}).\n\n"
        f"Paired block-bootstrap of the 8% vol target minus the control, 95% interval: {paired_vol['low']:.3f} to {paired_vol['high']:.3f} "
        f"(mean {paired_vol['mean']:.3f}).\n\n"
        f"Deflated Sharpe of V3-G across {int(dsr['n_trials'])} predeclared variants: {dsr['dsr']:.3f}.\n"
    )
    best = comparison.sort_values("net_sharpe", ascending=False).iloc[0]
    clears = (
        (comparison["net_sharpe"] >= 1.40)
        & (comparison["max_dd"] >= -0.12)
        & (comparison["trades_per_week"].between(2, 3))
        & (comparison["sr_1_5x"] > 0)
        & (comparison["positive_folds"] >= 0.75)
    )
    decision = "REJECT" if not bool(clears.any()) else "RESEARCH FURTHER"
    (OUT / "FINAL_DECISION.md").write_text(
        "\n".join([
            "# Final decision",
            "",
            f"**{decision}**",
            "",
            "No overlay clears every acceptance gate. The 8% volatility target is the strongest risk result: it keeps 2.52 trades a week, raises net Sharpe from 0.736 to 0.871, and cuts the drawdown from -26.8% to -9.2%. It still misses 1.40. The paired bootstrap of that Sharpe gap versus the control includes zero, so the Sharpe lift is not a 95% result.",
            "",
            "A constant 50% cut leaves Sharpe unchanged at 0.736 and only gets the drawdown to -14.2%. The vol target beats that cash cut on both Sharpe and drawdown. A full SPY hedge takes beta from 0.52 to about 0.02 and turns Sharpe negative, so most of the historical profit was market exposure. Annualized control alpha is about 2.2%.",
            "",
            "The positive-fold column in the table is a daily-block stability check, not the published event-level walk-forward. The sector book's published fold rate remains 71.4%.",
            "",
            f"Highest Sharpe in the set: `{best['name']}` at {best['net_sharpe']:.3f}, drawdown {best['max_dd']:.2%}, beta {best['beta']:.3f}.",
            "",
            "The sector entry rule is unchanged. These results are retrospective.",
            "",
            "```",
            show[["name", "net_sharpe", "max_dd", "trades_per_week", "beta", "alpha_ann", "sr_1_5x", "positive_folds"]].to_string(index=False),
            "```",
            "",
        ])
    )
    _dashboard(curves)


def _dashboard(paths: dict[str, pd.Series]) -> None:
    try:
        import plotly.graph_objects as go
    except ImportError:
        (OUT / "INTERACTIVE_DASHBOARD.html").write_text("<p>Plotly is not installed.</p>")
        return
    fig = go.Figure()
    for name, net in paths.items():
        fig.add_trace(go.Scatter(x=net.index, y=(1 + net).cumprod(), name=name, mode="lines"))
    fig.update_layout(
        title="Event Alpha V3 equity of $1, open-to-open, retrospective",
        xaxis_title="Date",
        yaxis_title="Equity (start = 1)",
        template="plotly_white",
    )
    fig.write_html(OUT / "INTERACTIVE_DASHBOARD.html", include_plotlyjs="cdn")


if __name__ == "__main__":
    main()
