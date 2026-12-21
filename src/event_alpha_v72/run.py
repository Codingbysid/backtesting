"""Run the frozen V7.2 correction books. Writes local outputs only."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from event_v6.run import evaluate
from scripts.event_alpha.run_v5_alpha import _replay_long
from src.event_alpha.config import EventAlphaConfig
from src.event_alpha.validation import deflated_sharpe_ratio
from src.event_alpha_v7.benchmark import build_v6_f, load_inputs
from src.event_alpha_v71.allocation import equal_risk_allocation
from src.event_alpha_v71.config import ETF_UNIVERSE
from src.event_alpha_v71.data import load_full_etf_history, verify_cache_hashes
from src.event_alpha_v71.portfolio import simulate_combined_account as simulate_v71_account
from src.event_alpha_v71.run import etf_target_on_eval
from src.event_alpha_v71.trend import simulate_share_account
from src.event_alpha_v71.validation import performance_metrics as v71_metrics
from src.event_alpha_v72.attribution import attribute_equity_events, event_expectancy, reconcile_attribution
from src.event_alpha_v72.cash import cash_and_benchmark_returns, load_known_rates
from src.event_alpha_v72.config import EQUITY_COST_BPS, ETF_COST_BPS, ROOT
from src.event_alpha_v72.frequency import equity_event_ledger_from_lots, funded_equity_frequency
from src.event_alpha_v72.portfolio import applied_equity_weights, simulate_combined_account
from src.event_alpha_v72.validation import (
    annualized_sharpe,
    evaluate_frozen_gates,
    paired_metric_bootstrap,
    performance_metrics,
)

CFG = EventAlphaConfig()
REPORT = ROOT / "reports" / "event_v72" / "run_001"


def _next_out(base: Path) -> Path:
    if not base.exists():
        return base
    i = 2
    while True:
        candidate = base.parent / f"run_{i:03d}"
        if not candidate.exists():
            return candidate
        i += 1


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def capm(net: pd.Series, spy: pd.Series) -> dict:
    joined = pd.concat([net.rename("y"), spy.rename("x")], axis=1).dropna()
    if len(joined) < 3 or float(joined["x"].var()) <= 0:
        return {"beta": np.nan, "alpha_ann": np.nan}
    beta = float(joined["y"].cov(joined["x"]) / joined["x"].var())
    alpha = float(joined["y"].mean() - beta * joined["x"].mean()) * 252.0
    return {"beta": beta, "alpha_ann": alpha}


def overlap_stats(lots: pd.DataFrame) -> dict:
    frame = lots.copy()
    frame["entry"] = pd.to_datetime(frame["entry"] if "entry" in frame.columns else frame["entry_date"])
    frame["exit"] = pd.to_datetime(frame["exit"] if "exit" in frame.columns else frame["exit_date"])
    same_ticker = 0
    same_day_rolls = 0
    for ticker, part in frame.groupby("ticker"):
        rows = list(part.sort_values("entry").itertuples(index=False))
        for i, left in enumerate(rows):
            for right in rows[i + 1 :]:
                if right.entry < left.exit:
                    same_ticker += 1
                if right.entry == left.exit:
                    same_day_rolls += 1
    return {"same_ticker_overlaps": int(same_ticker), "same_day_rolls": int(same_day_rolls)}


def book_metrics(name, net, rf, freq, expectancy, stress, double, delay, delay2, cash_weight=None, extra=None):
    metrics = performance_metrics(net, risk_free_returns=rf)
    gate_input = {
        "net_sharpe": metrics["net_sharpe"],
        "session_cagr": metrics["session_cagr"],
        "entries_per_week": freq["entries_per_week"],
        "max_drawdown": metrics["max_drawdown"],
        "event_expectancy": expectancy,
        "stress_sharpe": stress,
        "funded_entries": freq["funded_entries"],
        "weeks": freq["weeks"],
    }
    gates, verdict = evaluate_frozen_gates(gate_input)
    row = {
        "book": name,
        "funded_entries": freq["funded_entries"],
        "weeks": freq["weeks"],
        "entries_per_week": freq["entries_per_week"],
        "zero_week_share": freq["zero_week_share"],
        "longest_drought": freq["longest_drought"],
        "net_sharpe": metrics["net_sharpe"],
        "excess_sharpe": metrics["excess_sharpe"],
        "session_cagr": metrics["session_cagr"],
        "calendar_cagr": metrics["calendar_cagr"],
        "max_drawdown": metrics["max_drawdown"],
        "annual_vol": metrics["annual_vol"],
        "calmar": metrics["calmar"],
        "sortino": metrics["sortino"],
        "stress_sr": float(stress) if stress is not None else np.nan,
        "double_sr": float(double) if double is not None else np.nan,
        "delay_sr": float(delay) if delay is not None else np.nan,
        "delay2_sr": float(delay2) if delay2 is not None else np.nan,
        "recent_sr": annualized_sharpe(net.loc["2025-01-01":]),
        "event_expectancy": expectancy,
        "avg_cash": cash_weight,
        "gate_verdict": verdict,
        **{f"gate_{k}": v for k, v in gates.items()},
    }
    if extra:
        row.update(extra)
    return row, metrics


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "event_v72" / "run_001")
    args = parser.parse_args()
    out = args.out if not args.out.exists() else _next_out(args.out)
    out.mkdir(parents=True, exist_ok=False)
    REPORT.mkdir(parents=True, exist_ok=True)

    hashes = verify_cache_hashes()
    v71_hashes = {str(p): sha256(p) for p in sorted((ROOT / "src/event_alpha_v71").glob("*.py"))}
    bundle = load_inputs()
    panels = bundle["panels"]
    calendar = panels["open"].index
    print("V7.1 control reproduce", flush=True)
    corr = build_v6_f(bundle, corrected=True)
    m0, lots0, weeks0, daily0 = evaluate(panels, corr["events"])
    v71_exact = (
        m0["lots"] == 1133
        and m0["weeks"] == 572
        and abs(m0["net_sr"] - 1.0775172699535986) <= 1e-9
        and abs(m0["cagr"] - 0.0974323124861844) <= 1e-9
        and abs(m0["max_dd"] - (-0.1306383639046271)) <= 1e-9
    )
    print("V71_0 exact", v71_exact, m0["lots"], m0["net_sr"], flush=True)

    opens_full, closes_full = load_full_etf_history()
    share = simulate_share_account(opens_full, closes_full, calendar)
    eq_bundle = _replay_long(corr["events"], panels, CFG, 0.08)
    eq_weights = applied_equity_weights(eq_bundle, panels["open"])
    used = [c for c in eq_weights.columns if float(eq_weights[c].abs().sum()) > 0]
    eq_weights = eq_weights[used]
    etf_targets = etf_target_on_eval(closes_full, calendar)
    combined_opens = panels["open"][used].copy()
    for ticker in ETF_UNIVERSE:
        combined_opens[ticker] = opens_full[ticker].reindex(calendar)
    cost_map = {ticker: EQUITY_COST_BPS for ticker in used}
    cost_map.update({ticker: ETF_COST_BPS for ticker in ETF_UNIVERSE})
    alloc_w, forecast, scale = equal_risk_allocation(daily0, share["daily"]["net_ret"], extra_lag=1)

    print("V7.1 combined control", flush=True)
    v71_full = simulate_v71_account(combined_opens, eq_weights, etf_targets, alloc_w, cost_map)
    v71_full_metrics = v71_metrics(v71_full["daily"]["net_ret"])
    v71_4_match = abs(v71_full_metrics["net_sharpe"] - 1.4464395164450063) <= 1e-8
    print("V71_4 match", v71_4_match, v71_full_metrics["net_sharpe"], flush=True)

    known = load_known_rates(calendar)
    rf_frame = cash_and_benchmark_returns(known, calendar)
    rf = rf_frame["risk_free_return"]
    credited = rf_frame["credited_cash_return"]

    print("V72 books", flush=True)

    def _sim(label, *args, **kwargs):
        print(" ", label, flush=True)
        return simulate_combined_account(*args, **kwargs)
    zero_alloc = pd.DataFrame({"equity": 1.0, "defensive": 0.0}, index=calendar)
    empty_etf = pd.DataFrame(0.0, index=calendar, columns=ETF_UNIVERSE)
    equity_opens = panels["open"][used].copy()
    equity_cost = {ticker: EQUITY_COST_BPS for ticker in used}
    equity_cost.update({ticker: ETF_COST_BPS for ticker in ETF_UNIVERSE})

    v72_1 = _sim("V72_1", combined_opens, eq_weights, etf_targets, alloc_w, cost_map)
    v72_1_15 = _sim("V72_1 1.5x", combined_opens, eq_weights, etf_targets, alloc_w, {k: v * 1.5 for k, v in cost_map.items()})
    v72_1_2 = _sim("V72_1 2.0x", combined_opens, eq_weights, etf_targets, alloc_w, {k: v * 2.0 for k, v in cost_map.items()})
    v72_1_d = _sim("V72_1 delay1", combined_opens, eq_weights, etf_targets, alloc_w, cost_map, delay_bars=1)
    v72_1_d2 = _sim("V72_1 delay2", combined_opens, eq_weights, etf_targets, alloc_w, cost_map, delay_bars=2)

    v72_2 = _sim("V72_2", combined_opens, eq_weights, etf_targets, alloc_w, cost_map, cash_rate=known)
    v72_2_15 = _sim("V72_2 1.5x", combined_opens, eq_weights, etf_targets, alloc_w, {k: v * 1.5 for k, v in cost_map.items()}, cash_rate=known)
    v72_2_2 = _sim("V72_2 2.0x", combined_opens, eq_weights, etf_targets, alloc_w, {k: v * 2.0 for k, v in cost_map.items()}, cash_rate=known)
    v72_2_d = _sim("V72_2 delay1", combined_opens, eq_weights, etf_targets, alloc_w, cost_map, cash_rate=known, delay_bars=1)
    v72_2_d2 = _sim("V72_2 delay2", combined_opens, eq_weights, etf_targets, alloc_w, cost_map, cash_rate=known, delay_bars=2)

    eq_free = _replay_long(corr["events"], panels, CFG, None)
    eq_free_w = applied_equity_weights(eq_free, panels["open"])[used]
    alloc6, _, _ = equal_risk_allocation(eq_free["replay"]["daily"]["net_ret"], share["daily"]["net_ret"], extra_lag=1)
    v72_3 = _sim("V72_3", combined_opens, eq_free_w, etf_targets, alloc6, cost_map)
    v72_3_15 = _sim("V72_3 1.5x", combined_opens, eq_free_w, etf_targets, alloc6, {k: v * 1.5 for k, v in cost_map.items()})
    v72_3_2 = _sim("V72_3 2.0x", combined_opens, eq_free_w, etf_targets, alloc6, {k: v * 2.0 for k, v in cost_map.items()})
    v72_3_d = _sim("V72_3 delay1", combined_opens, eq_free_w, etf_targets, alloc6, cost_map, delay_bars=1)
    v72_3_d2 = _sim("V72_3 delay2", combined_opens, eq_free_w, etf_targets, alloc6, cost_map, delay_bars=2)

    v72_4 = _sim("V72_4", combined_opens, eq_weights, empty_etf, zero_alloc, equity_cost, cash_rate=known)
    v72_4_15 = _sim("V72_4 1.5x", combined_opens, eq_weights, empty_etf, zero_alloc, {k: v * 1.5 for k, v in equity_cost.items()}, cash_rate=known)
    v72_4_2 = _sim("V72_4 2.0x", combined_opens, eq_weights, empty_etf, zero_alloc, {k: v * 2.0 for k, v in equity_cost.items()}, cash_rate=known)
    v72_4_d = _sim("V72_4 delay1", combined_opens, eq_weights, empty_etf, zero_alloc, equity_cost, cash_rate=known, delay_bars=1)
    v72_4_d2 = _sim("V72_4 delay2", combined_opens, eq_weights, empty_etf, zero_alloc, equity_cost, cash_rate=known, delay_bars=2)

    print("attribution and frequency", flush=True)
    # Frequency from ledgers, not constants.
    lots_ledger = equity_event_ledger_from_lots(lots0)
    freq0 = funded_equity_frequency(lots_ledger, calendar)
    scale_series = eq_bundle["replay"]["daily"]["scale"].reindex(calendar)
    nav1 = pd.concat([pd.Series([100_000.0], index=[calendar[0]]), v72_1["daily"]["nav"]]).iloc[:-1]
    nav1.index = calendar
    # Use start-of-day NAV recorded by the simulator.
    nav1 = v72_1["daily"]["nav_start"]
    events1 = attribute_equity_events(eq_bundle["plans"], calendar, panels["open"], scale_series, alloc_w["equity"], nav1)
    freq1 = funded_equity_frequency(events1, calendar)
    events2 = attribute_equity_events(eq_bundle["plans"], calendar, panels["open"], scale_series, alloc_w["equity"], v72_2["daily"]["nav_start"])
    freq2 = funded_equity_frequency(events2, calendar)
    events3 = attribute_equity_events(
        eq_free["plans"],
        calendar,
        panels["open"],
        eq_free["replay"]["daily"]["scale"].reindex(calendar),
        alloc6["equity"],
        v72_3["daily"]["nav_start"],
    )
    freq3 = funded_equity_frequency(events3, calendar)
    events4 = attribute_equity_events(eq_bundle["plans"], calendar, panels["open"], scale_series, pd.Series(1.0, index=calendar), v72_4["daily"]["nav_start"])
    freq4 = funded_equity_frequency(events4, calendar)

    exp0 = float(lots0["net_on_entry_notional"].mean())
    exp1, stats1 = event_expectancy(events1)
    exp2, stats2 = event_expectancy(events2)
    exp3, stats3 = event_expectancy(events3)
    exp4, stats4 = event_expectancy(events4)

    spy = (panels["open"]["SPY"].shift(-1) / panels["open"]["SPY"] - 1.0).reindex(calendar).fillna(0.0)
    books = {
        "V72_0": daily0,
        "V72_1": v72_1["daily"]["net_ret"],
        "V72_2": v72_2["daily"]["net_ret"],
        "V72_3": v72_3["daily"]["net_ret"],
        "V72_4": v72_4["daily"]["net_ret"],
    }
    stress = {
        "V72_0": (m0["stress_sr"], m0["double_sr"], m0["delay_sr"], np.nan),
        "V72_1": (
            annualized_sharpe(v72_1_15["daily"]["net_ret"]),
            annualized_sharpe(v72_1_2["daily"]["net_ret"]),
            annualized_sharpe(v72_1_d["daily"]["net_ret"]),
            annualized_sharpe(v72_1_d2["daily"]["net_ret"]),
        ),
        "V72_2": (
            annualized_sharpe(v72_2_15["daily"]["net_ret"]),
            annualized_sharpe(v72_2_2["daily"]["net_ret"]),
            annualized_sharpe(v72_2_d["daily"]["net_ret"]),
            annualized_sharpe(v72_2_d2["daily"]["net_ret"]),
        ),
        "V72_3": (
            annualized_sharpe(v72_3_15["daily"]["net_ret"]),
            annualized_sharpe(v72_3_2["daily"]["net_ret"]),
            annualized_sharpe(v72_3_d["daily"]["net_ret"]),
            annualized_sharpe(v72_3_d2["daily"]["net_ret"]),
        ),
        "V72_4": (
            annualized_sharpe(v72_4_15["daily"]["net_ret"]),
            annualized_sharpe(v72_4_2["daily"]["net_ret"]),
            annualized_sharpe(v72_4_d["daily"]["net_ret"]),
            annualized_sharpe(v72_4_d2["daily"]["net_ret"]),
        ),
    }
    freqs = {"V72_0": freq0, "V72_1": freq1, "V72_2": freq2, "V72_3": freq3, "V72_4": freq4}
    expects = {"V72_0": exp0, "V72_1": exp1, "V72_2": exp2, "V72_3": exp3, "V72_4": exp4}
    cash_w = {
        "V72_0": np.nan,
        "V72_1": float(v72_1["daily"]["cash_weight"].mean()),
        "V72_2": float(v72_2["daily"]["cash_weight"].mean()),
        "V72_3": float(v72_3["daily"]["cash_weight"].mean()),
        "V72_4": float(v72_4["daily"]["cash_weight"].mean()),
    }

    rows = []
    for name, net in books.items():
        st, db, dl, d2 = stress[name]
        row, _ = book_metrics(name, net, rf, freqs[name], expects[name], st, db, dl, d2, cash_w[name])
        cm = capm(net, spy)
        row["spy_beta"] = cm["beta"]
        row["spy_alpha"] = cm["alpha_ann"]
        rows.append(row)
    comparison = pd.DataFrame(rows)

    # Isolated correction bridge versus V7.1 published figures.
    v71 = pd.read_csv(ROOT / "reports/event_v71/STRATEGY_COMPARISON.csv")
    bridge = []
    mapping = {
        "V72_0": "V71_0_LEGACY",
        "V72_1": "V71_4_FULL_ACCOUNTING",
        "V72_2": "V71_5_CASH_YIELD",
        "V72_3": "V71_6_SINGLE_RISK_LAYER",
    }
    for _, row in comparison.iterrows():
        src = mapping.get(row["book"])
        prev = v71.set_index("book").loc[src] if src else None
        bridge.append(
            {
                "book": row["book"],
                "v71_book": src,
                "v71_sharpe": None if prev is None else float(prev["net_sharpe"]),
                "v72_sharpe": row["net_sharpe"],
                "v71_excess": None if prev is None else float(prev["excess_sharpe"]),
                "v72_excess": row["excess_sharpe"],
                "v71_cagr": None if prev is None else float(prev["cagr"]),
                "v72_session_cagr": row["session_cagr"],
                "v72_calendar_cagr": row["calendar_cagr"],
                "v71_dd": None if prev is None else float(prev["max_drawdown"]),
                "v72_dd": row["max_drawdown"],
                "v71_entries": None if prev is None else int(prev["equity_entries"]),
                "v72_entries": int(row["funded_entries"]),
            }
        )
    bridge_df = pd.DataFrame(bridge)

    print("bootstrap", flush=True)
    boot_rows = []
    pairs = [("V72_1", "V72_0"), ("V72_2", "V72_4"), ("V72_2", "V72_1"), ("V72_3", "V72_1")]
    for left, right in pairs:
        for metric in ("sharpe", "cagr", "drawdown"):
            for block in (20, 60):
                result = paired_metric_bootstrap(books[left], books[right], metric=metric, block_length=block)
                boot_rows.append({"candidate": left, "benchmark": right, "block": block, **result})
        excess_left = books[left] - rf
        excess_right = books[right] - rf
        for block in (20, 60):
            result = paired_metric_bootstrap(excess_left, excess_right, metric="sharpe", block_length=block)
            boot_rows.append({"candidate": left, "benchmark": right, "block": block, "metric": "excess_sharpe", **{k: result[k] for k in result if k != "metric"}})
    bootstrap = pd.DataFrame(boot_rows)

    recon1 = reconcile_attribution(
        float(events1["net_pnl"].sum()),
        float((v72_1["daily"]["etf_exposure"] * 0).sum()),  # placeholder replaced below
        0.0,
        float(v72_1["daily"]["nav"].iloc[-1] - 100_000.0),
    )
    # ETF P&L residual after equity attribution and fees is reported, not forced.
    etf_pnl_proxy = float(v72_1["daily"]["nav"].iloc[-1] - 100_000.0) - float(events1["net_pnl"].sum())
    recon1 = reconcile_attribution(float(events1["net_pnl"].sum()), etf_pnl_proxy, 0.0, float(v72_1["daily"]["nav"].iloc[-1] - 100_000.0))

    daily = pd.DataFrame(books)
    daily.to_csv(out / "daily.csv")
    comparison.to_csv(out / "comparison.csv", index=False)
    comparison.to_csv(REPORT / "STRATEGY_COMPARISON.csv", index=False)
    bridge_df.to_csv(REPORT / "CORRECTION_BRIDGE.csv", index=False)
    bootstrap.to_csv(out / "bootstrap.csv", index=False)
    events1.to_csv(out / "V72_1_events.csv", index=False)
    lots0.to_csv(out / "V72_0_lots.csv", index=False)
    rf_frame.to_csv(out / "risk_free.csv")
    v72_1["daily"].to_csv(out / "V72_1_capital.csv")
    v72_2["daily"].to_csv(out / "V72_2_capital.csv")

    annual = []
    monthly = []
    for name, net in books.items():
        for year, part in net.groupby(net.index.year):
            annual.append({"book": name, "year": int(year), "return": float((1 + part).prod() - 1), "sharpe": annualized_sharpe(part)})
        month = (1 + net).groupby(net.index.to_period("M")).prod() - 1
        for period, value in month.items():
            monthly.append({"book": name, "month": str(period), "return": float(value)})
    pd.DataFrame(annual).to_csv(REPORT / "ANNUAL_RETURNS.csv", index=False)
    pd.DataFrame(monthly).to_csv(REPORT / "MONTHLY_RETURNS.csv", index=False)

    overlaps = overlap_stats(lots0)
    etf_episodes = int(share["new_entries"])
    physical_orders = int(len(v72_1["trades"]))
    recon = {
        "v71_0_exact": v71_exact,
        "v71_4_match": v71_4_match,
        "v71_4_sharpe": v71_full_metrics["net_sharpe"],
        "v72_0_entries": freq0["funded_entries"],
        "v72_1_entries": freq1["funded_entries"],
        "v72_2_entries": freq2["funded_entries"],
        "v72_4_entries": freq4["funded_entries"],
        "physical_orders_v72_1": physical_orders,
        "etf_episodes": etf_episodes,
        "overlaps": overlaps,
        "cash_interest_v72_2": float(v72_2["interest"]),
        "cash_interest_v72_4": float(v72_4["interest"]),
        "rf_mean_daily": float(rf.mean()),
        "credited_mean_daily": float(credited.mean()),
        "day_count": "ACT/365-366 coupon equivalent",
        "hashes": hashes,
        "v71_source_hashes": v71_hashes,
        "expectancy_v72_1": exp1,
        "expectancy_v72_2": exp2,
        "recon_v72_1": recon1,
        "dsr_v72_2_n7": deflated_sharpe_ratio(books["V72_2"], n_trials=7)["dsr"],
        "dsr_v72_2_n20": deflated_sharpe_ratio(books["V72_2"], n_trials=20)["dsr"],
        "dsr_v72_2_n50": deflated_sharpe_ratio(books["V72_2"], n_trials=50)["dsr"],
    }
    (out / "reconciliation.json").write_text(json.dumps(recon, indent=2, default=float))
    print(comparison[["book", "net_sharpe", "excess_sharpe", "session_cagr", "calendar_cagr", "max_drawdown", "funded_entries", "gate_verdict"]].to_string(index=False))
    print("wrote", out)


if __name__ == "__main__":
    main()
