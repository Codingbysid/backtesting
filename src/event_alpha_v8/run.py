"""Run the frozen V8 books. Writes local outputs only."""

from __future__ import annotations

import argparse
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
from src.event_alpha_v71.data import load_full_etf_history, verify_cache_hashes
from src.event_alpha_v71.trend import execution_schedule
from src.event_alpha_v72.cash import cash_and_benchmark_returns, load_known_rates
from src.event_alpha_v72.config import EQUITY_COST_BPS, ETF_COST_BPS, ROOT
from src.event_alpha_v72.frequency import equity_event_ledger_from_lots, funded_equity_frequency
from src.event_alpha_v72.portfolio import applied_equity_weights
from src.event_alpha_v72.validation import annualized_sharpe, evaluate_frozen_gates, paired_metric_bootstrap, performance_metrics
from src.event_alpha_v8.account import simulate_book
from src.event_alpha_v8.allocation import idle_increment_path, minvar_allocation_path
from src.event_alpha_v8.etf import BROAD_ETFS, ORIGINAL_ETFS, weekly_targets
from src.event_alpha_v8.membership import date_added_eligible

CFG = EventAlphaConfig()
REPORT = ROOT / "reports" / "event_v8"


def _next_out(base: Path) -> Path:
    if not base.exists():
        return base
    i = 2
    while True:
        candidate = base.parent / f"run_{i:03d}"
        if not candidate.exists():
            return candidate
        i += 1


def load_broad_closes_opens():
    opens, closes = load_full_etf_history()
    extra = pd.read_parquet(ROOT / "outputs/event_v8/data/etf_broad_ohlcv.parquet")
    extra.index = pd.to_datetime(extra.index).tz_localize(None).normalize()
    for ticker in BROAD_ETFS:
        if ticker in ORIGINAL_ETFS:
            continue
        opens[ticker] = extra[f"open_{ticker}"]
        closes[ticker] = extra[f"close_{ticker}"]
    return opens, closes


def eval_targets(closes, calendar, tickers, method, delay_bars=0):
    decided = weekly_targets(closes[tickers], tickers, method)
    schedule = execution_schedule(closes.index, calendar, delay_bars=delay_bars)
    rows = []
    current = pd.Series(0.0, index=tickers)
    for dt in calendar:
        if bool(schedule.loc[dt, "execute"]) and pd.notna(schedule.loc[dt, "decision_date"]):
            current = decided.loc[pd.Timestamp(schedule.loc[dt, "decision_date"]), tickers].astype(float)
        rows.append(current)
    return pd.DataFrame(rows, index=calendar)


def sleeve_returns_from_targets(opens, targets, cost_bps=5.0):
    tickers = list(targets.columns)
    rets = []
    prev = pd.Series(0.0, index=tickers)
    for i, dt in enumerate(targets.index):
        w = targets.loc[dt]
        cost = float((w - prev).abs().sum()) * cost_bps / 10_000.0
        gross = 0.0
        if i < len(targets) - 1:
            o0 = opens.loc[dt, tickers]
            o1 = opens.loc[targets.index[i + 1], tickers]
            gross = float((w * (o1 / o0 - 1.0)).sum())
        rets.append(gross - cost)
        prev = w
    return pd.Series(rets, index=targets.index)


def capm(net, spy):
    joined = pd.concat([net.rename("y"), spy.rename("x")], axis=1).dropna()
    if len(joined) < 3 or float(joined["x"].var()) <= 0:
        return {"beta": np.nan, "alpha_ann": np.nan}
    beta = float(joined["y"].cov(joined["x"]) / joined["x"].var())
    alpha = float(joined["y"].mean() - beta * joined["x"].mean()) * 252.0
    return {"beta": beta, "alpha_ann": alpha}


def summarize(name, net, rf, entries, weeks, expectancy, stress, double, delay, cash, data_quality, etf_entries):
    metrics = performance_metrics(net, rf)
    gates, verdict = evaluate_frozen_gates(
        {
            "net_sharpe": metrics["net_sharpe"],
            "session_cagr": metrics["session_cagr"],
            "entries_per_week": entries / weeks if weeks else np.nan,
            "max_drawdown": metrics["max_drawdown"],
            "event_expectancy": expectancy,
            "stress_sharpe": stress,
            "funded_entries": entries,
            "weeks": weeks,
        }
    )
    cm = capm(net, spy_holder["spy"])
    return {
        "book": name,
        "data_quality": data_quality,
        "equity_entries": entries,
        "etf_entries": etf_entries,
        "entries_per_week": entries / weeks if weeks else np.nan,
        "net_sharpe": metrics["net_sharpe"],
        "excess_sharpe": metrics["excess_sharpe"],
        "session_cagr": metrics["session_cagr"],
        "calendar_cagr": metrics["calendar_cagr"],
        "max_drawdown": metrics["max_drawdown"],
        "annual_vol": metrics["annual_vol"],
        "avg_cash": cash,
        "stress_sr": stress,
        "double_sr": double,
        "delay_sr": delay,
        "recent_sr": annualized_sharpe(net.loc["2025-01-01":]),
        "event_expectancy": expectancy,
        "gate_verdict": verdict,
        "spy_beta": cm["beta"],
        "spy_alpha": cm["alpha_ann"],
        **{f"gate_{k}": v for k, v in gates.items()},
    }


spy_holder = {}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "event_v8" / "run_001")
    args = parser.parse_args()
    out = args.out if not args.out.exists() else _next_out(args.out)
    out.mkdir(parents=True, exist_ok=False)
    REPORT.mkdir(parents=True, exist_ok=True)

    verify_cache_hashes()
    bundle = load_inputs()
    panels = bundle["panels"]
    calendar = panels["open"].index
    weeks = 572
    spy_holder["spy"] = (panels["open"]["SPY"].shift(-1) / panels["open"]["SPY"] - 1.0).reindex(calendar).fillna(0.0)
    known = load_known_rates(calendar)
    rf = cash_and_benchmark_returns(known, calendar)["risk_free_return"]

    v72 = pd.read_csv(ROOT / "outputs/event_v72/run_001/daily.csv", index_col=0, parse_dates=True)
    v72_cmp = pd.read_csv(ROOT / "reports/event_v72/run_001/STRATEGY_COMPARISON.csv").set_index("book")

    print("equity controls", flush=True)
    corr = build_v6_f(bundle, corrected=True)
    m0, lots0, _, daily0 = evaluate(panels, corr["events"])
    eq_bundle = _replay_long(corr["events"], panels, CFG, 0.08)
    eq_weights = applied_equity_weights(eq_bundle, panels["open"])
    used = [c for c in eq_weights.columns if float(eq_weights[c].abs().sum()) > 0]
    eq_weights = eq_weights[used]

    opens_all, closes_all = load_broad_closes_opens()
    original_targets = eval_targets(closes_all, calendar, ORIGINAL_ETFS, "inverse_vol")
    broad_inv = eval_targets(closes_all, calendar, BROAD_ETFS, "inverse_vol")
    broad_grp = eval_targets(closes_all, calendar, BROAD_ETFS, "grouped")

    def make_opens(eq_cols, etf_cols):
        frame = panels["open"][eq_cols].copy()
        for ticker in etf_cols:
            frame[ticker] = opens_all[ticker].reindex(calendar)
        return frame

    def costs(eq_cols, etf_cols, mult=1.0):
        mapping = {t: EQUITY_COST_BPS * mult for t in eq_cols}
        mapping.update({t: ETF_COST_BPS * mult for t in etf_cols})
        return mapping

    books = {}
    meta = {}

    # V8_0 / V8_1 reuse frozen V7.2 paths.
    books["V8_0"] = v72["V72_1"]
    books["V8_1"] = v72["V72_2"]
    meta["V8_0"] = dict(entries=int(v72_cmp.loc["V72_1", "funded_entries"]), expectancy=float(v72_cmp.loc["V72_1", "event_expectancy"]), stress=float(v72_cmp.loc["V72_1", "stress_sr"]), double=float(v72_cmp.loc["V72_1", "double_sr"]), delay=float(v72_cmp.loc["V72_1", "delay_sr"]), cash=float(v72_cmp.loc["V72_1", "avg_cash"]), quality="SURVIVOR_UNIVERSE", etf=104)
    meta["V8_1"] = dict(entries=int(v72_cmp.loc["V72_2", "funded_entries"]), expectancy=float(v72_cmp.loc["V72_2", "event_expectancy"]), stress=float(v72_cmp.loc["V72_2", "stress_sr"]), double=float(v72_cmp.loc["V72_2", "double_sr"]), delay=float(v72_cmp.loc["V72_2", "delay_sr"]), cash=float(v72_cmp.loc["V72_2", "avg_cash"]), quality="SURVIVOR_UNIVERSE", etf=104)

    print("V8_2 date-added sensitivity", flush=True)
    universe = pd.read_csv(ROOT / "outputs/event_alpha_v5/universe_sp500.csv")
    added = {str(r.ticker): pd.to_datetime(r.date_added, errors="coerce") for r in universe.itertuples(index=False)}
    filtered = [e for e in corr["events"] if date_added_eligible(e.ticker, e.signal_date, added)]
    m2, lots2, _, daily2 = evaluate(panels, filtered)
    eq2 = _replay_long(filtered, panels, CFG, 0.08)
    w2 = applied_equity_weights(eq2, panels["open"])
    used2 = [c for c in w2.columns if float(w2[c].abs().sum()) > 0]
    w2 = w2[used2]
    share_orig = sleeve_returns_from_targets(opens_all.reindex(calendar), original_targets)
    alloc2, _, _ = equal_risk_allocation(daily2, share_orig, extra_lag=1)
    opens2 = make_opens(used2, ORIGINAL_ETFS)
    zero2 = simulate_book(opens2, w2, original_targets, alloc2, costs(used2, ORIGINAL_ETFS))
    cash2 = simulate_book(opens2, w2, original_targets, alloc2, costs(used2, ORIGINAL_ETFS), cash_rate=known)
    z2_15 = simulate_book(opens2, w2, original_targets, alloc2, costs(used2, ORIGINAL_ETFS, 1.5))
    z2_2 = simulate_book(opens2, w2, original_targets, alloc2, costs(used2, ORIGINAL_ETFS, 2.0))
    z2_d = simulate_book(opens2, w2, original_targets, alloc2, costs(used2, ORIGINAL_ETFS), delay_bars=1)
    books["V8_2"] = zero2["daily"]["net_ret"]
    books["V8_2_CASH"] = cash2["daily"]["net_ret"]
    freq2 = funded_equity_frequency(equity_event_ledger_from_lots(lots2), calendar)
    meta["V8_2"] = dict(entries=freq2["funded_entries"], expectancy=float(m2["expectancy_bps"]) / 10000.0, stress=annualized_sharpe(z2_15["daily"]["net_ret"]), double=annualized_sharpe(z2_2["daily"]["net_ret"]), delay=annualized_sharpe(z2_d["daily"]["net_ret"]), cash=float(zero2["daily"]["cash_weight"].mean()), quality="PARTIAL_POINT_IN_TIME", etf=104)
    c2_15 = simulate_book(opens2, w2, original_targets, alloc2, costs(used2, ORIGINAL_ETFS, 1.5), cash_rate=known)
    c2_2 = simulate_book(opens2, w2, original_targets, alloc2, costs(used2, ORIGINAL_ETFS, 2.0), cash_rate=known)
    c2_d = simulate_book(opens2, w2, original_targets, alloc2, costs(used2, ORIGINAL_ETFS), cash_rate=known, delay_bars=1)
    meta["V8_2_CASH"] = dict(
        meta["V8_2"],
        cash=float(cash2["daily"]["cash_weight"].mean()),
        stress=annualized_sharpe(c2_15["daily"]["net_ret"]),
        double=annualized_sharpe(c2_2["daily"]["net_ret"]),
        delay=annualized_sharpe(c2_d["daily"]["net_ret"]),
    )

    def run_combo(label, etf_targets, etf_cols, method_ret, allocation=None, extra=None, equity_w=None, equity_ret=None, used_names=None):
        print(label, flush=True)
        equity_w = eq_weights if equity_w is None else equity_w
        equity_ret = daily0 if equity_ret is None else equity_ret
        used_names = used if used_names is None else used_names
        alloc = allocation if allocation is not None else equal_risk_allocation(equity_ret, method_ret, extra_lag=1)[0]
        opens = make_opens(used_names, etf_cols)
        zero = simulate_book(opens, equity_w, etf_targets, alloc, costs(used_names, etf_cols), extra_defensive=extra)
        cash = simulate_book(opens, equity_w, etf_targets, alloc, costs(used_names, etf_cols), cash_rate=known, extra_defensive=extra)
        s15 = simulate_book(opens, equity_w, etf_targets, alloc, costs(used_names, etf_cols, 1.5), extra_defensive=extra)
        s2 = simulate_book(opens, equity_w, etf_targets, alloc, costs(used_names, etf_cols, 2.0), extra_defensive=extra)
        d1 = simulate_book(opens, equity_w, etf_targets, alloc, costs(used_names, etf_cols), delay_bars=1, extra_defensive=extra)
        books[label] = zero["daily"]["net_ret"]
        books[label + "_CASH"] = cash["daily"]["net_ret"]
        etf_entries = int(sum(1 for t in zero["trades"].itertuples(index=False) if t.new_entry and t.ticker in etf_cols))
        freq = funded_equity_frequency(equity_event_ledger_from_lots(lots0), calendar)
        meta[label] = dict(entries=freq["funded_entries"], expectancy=float(m0["expectancy_bps"]) / 10000.0, stress=annualized_sharpe(s15["daily"]["net_ret"]), double=annualized_sharpe(s2["daily"]["net_ret"]), delay=annualized_sharpe(d1["daily"]["net_ret"]), cash=float(zero["daily"]["cash_weight"].mean()), quality="SURVIVOR_UNIVERSE", etf=etf_entries, fees=zero["fees"])
        c15 = simulate_book(opens, equity_w, etf_targets, alloc, costs(used_names, etf_cols, 1.5), cash_rate=known, extra_defensive=extra)
        c2 = simulate_book(opens, equity_w, etf_targets, alloc, costs(used_names, etf_cols, 2.0), cash_rate=known, extra_defensive=extra)
        cd = simulate_book(opens, equity_w, etf_targets, alloc, costs(used_names, etf_cols), cash_rate=known, delay_bars=1, extra_defensive=extra)
        meta[label + "_CASH"] = dict(
            meta[label],
            cash=float(cash["daily"]["cash_weight"].mean()),
            interest=cash["interest"],
            stress=annualized_sharpe(c15["daily"]["net_ret"]),
            double=annualized_sharpe(c2["daily"]["net_ret"]),
            delay=annualized_sharpe(cd["daily"]["net_ret"]),
        )
        return zero, cash, alloc

    broad_inv_ret = sleeve_returns_from_targets(opens_all.reindex(calendar), broad_inv)
    broad_grp_ret = sleeve_returns_from_targets(opens_all.reindex(calendar), broad_grp)
    orig_ret = share_orig
    run_combo("V8_4", broad_inv, BROAD_ETFS, broad_inv_ret)
    run_combo("V8_5", broad_grp, BROAD_ETFS, broad_grp_ret)

    fallback, _, _ = equal_risk_allocation(daily0, orig_ret, extra_lag=1)
    minvar = minvar_allocation_path(daily0, orig_ret, fallback)
    run_combo("V8_6", original_targets, ORIGINAL_ETFS, orig_ret, allocation=minvar)

    base_alloc, _, _ = equal_risk_allocation(daily0, orig_ret, extra_lag=1)
    # Cash weight proxy from V72_1 capital if available, else 1 - allocation sum.
    cash_proxy = 1.0 - base_alloc.sum(axis=1)
    extra = idle_increment_path(base_alloc, daily0, orig_ret, cash_proxy)
    run_combo("V8_7", original_targets, ORIGINAL_ETFS, orig_ret, allocation=base_alloc, extra=extra)

    grp_alloc, _, _ = equal_risk_allocation(daily0, broad_grp_ret, extra_lag=1)
    extra8 = idle_increment_path(grp_alloc, daily0, broad_grp_ret, 1.0 - grp_alloc.sum(axis=1))
    run_combo("V8_8", broad_grp, BROAD_ETFS, broad_grp_ret, allocation=grp_alloc, extra=extra8)

    rows = []
    for name, net in books.items():
        info = meta[name]
        rows.append(summarize(name, net, rf, info["entries"], weeks, info["expectancy"], info["stress"], info["double"], info["delay"], info["cash"], info["quality"], info["etf"]))
    # DATA_BLOCKED placeholder
    rows.append({"book": "V8_3", "data_quality": "DATA_BLOCKED", "gate_verdict": "DATA_BLOCKED"})
    comparison = pd.DataFrame(rows)
    daily = pd.DataFrame(books)
    daily.to_csv(out / "daily.csv")
    comparison.to_csv(out / "comparison.csv", index=False)
    comparison.to_csv(REPORT / "STRATEGY_COMPARISON.csv", index=False)

    print("bootstrap", flush=True)
    boot = []
    for name, net in books.items():
        bench = books["V8_1"] if name.endswith("_CASH") or name == "V8_1" else books["V8_0"]
        if name in {"V8_0", "V8_1"}:
            continue
        for block in (20, 60):
            result = paired_metric_bootstrap(net, bench, metric="sharpe", block_length=block)
            boot.append({"book": name, "benchmark": "V8_1" if bench is books["V8_1"] else "V8_0", "block": block, **result})
    pd.DataFrame(boot).to_csv(out / "bootstrap.csv", index=False)

    annual = []
    monthly = []
    for name, net in books.items():
        for year, part in net.groupby(net.index.year):
            annual.append({"book": name, "year": int(year), "return": float((1 + part).prod() - 1)})
        month = (1 + net).groupby(net.index.to_period("M")).prod() - 1
        for period, value in month.items():
            monthly.append({"book": name, "month": str(period), "return": float(value)})
    pd.DataFrame(annual).to_csv(REPORT / "ANNUAL_RETURNS.csv", index=False)
    pd.DataFrame(monthly).to_csv(REPORT / "MONTHLY_RETURNS.csv", index=False)

    # ETF correlations on evaluation closes
    eval_close = closes_all.reindex(calendar)[BROAD_ETFS]
    eval_close.pct_change(fill_method=None).corr().to_csv(REPORT / "ETF_CORRELATION_MATRIX.csv")

    recon = {
        "v8_2_events_kept": len(filtered),
        "v8_2_events_dropped": len(corr["events"]) - len(filtered),
        "v8_2_lots": int(m2["lots"]),
        "idle_mean_v8_7": float(extra.mean()),
        "idle_mean_v8_8": float(extra8.mean()),
        "dsr_best_n20": None,
    }
    scored = comparison.dropna(subset=["net_sharpe"])
    if not scored.empty:
        best = scored.sort_values("net_sharpe", ascending=False).iloc[0]["book"]
        recon["best_sharpe_book"] = best
        recon["dsr_best_n20"] = deflated_sharpe_ratio(books[best], n_trials=20)["dsr"]
    (out / "reconciliation.json").write_text(json.dumps(recon, indent=2, default=float))
    print(comparison[["book", "net_sharpe", "excess_sharpe", "session_cagr", "max_drawdown", "gate_verdict"]].to_string(index=False))
    print("wrote", out)


if __name__ == "__main__":
    main()
