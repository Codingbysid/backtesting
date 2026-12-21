"""Run the frozen V8.1 correction books."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.event_alpha_v71.allocation import equal_risk_allocation
from src.event_alpha_v72.config import ROOT
from src.event_alpha_v72.frequency import funded_equity_frequency
from src.event_alpha_v72.portfolio import simulate_combined_account
from src.event_alpha_v72.validation import annualized_sharpe, evaluate_frozen_gates, performance_metrics
from src.event_alpha_v8.account import simulate_book
from src.event_alpha_v8.allocation import idle_increment_path
from src.event_alpha_v81.account import simulate_physical_book
from src.event_alpha_v81.attribution import (
    attribute_combined_events,
    funded_expectancy,
    reconcile_book,
    sleeve_pnl_from_holdings,
)
from src.event_alpha_v81.cash import cash_difference_summary, legacy_sleeve_proxy
from src.event_alpha_v81.inputs import combined_opens, cost_map, load_research_inputs

REPORT = ROOT / "reports" / "event_v81"


def _next_out(base: Path) -> Path:
    if not base.exists():
        return base
    index = 2
    while True:
        candidate = base.parent / f"run_{index:03d}"
        if not candidate.exists():
            return candidate
        index += 1


def capm(net, spy):
    joined = pd.concat([net.rename("y"), spy.rename("x")], axis=1).dropna()
    if len(joined) < 3 or float(joined["x"].var()) <= 0:
        return {"beta": np.nan, "alpha_ann": np.nan}
    beta = float(joined["y"].cov(joined["x"]) / joined["x"].var())
    alpha = float(joined["y"].mean() - beta * joined["x"].mean()) * 252.0
    return {"beta": beta, "alpha_ann": alpha}


def score_book(name, result, rf, ledger, spy, quality):
    net = result["daily"]["net_ret"]
    metrics = performance_metrics(net, rf)
    freq = funded_equity_frequency(ledger, net.index) if ledger is not None and not ledger.empty else {
        "funded_entries": 0,
        "weeks": 572,
        "entries_per_week": 0.0,
        "zero_week_share": 1.0,
        "longest_drought": 572,
    }
    expectancy = funded_expectancy(ledger)
    gates, verdict = evaluate_frozen_gates(
        {
            "net_sharpe": metrics["net_sharpe"],
            "session_cagr": metrics["session_cagr"],
            "entries_per_week": freq["entries_per_week"],
            "max_drawdown": metrics["max_drawdown"],
            "event_expectancy": expectancy,
            "stress_sharpe": result.get("stress"),
            "funded_entries": freq["funded_entries"],
            "weeks": freq["weeks"],
        }
    )
    model = capm(net, spy)
    daily = result["daily"]
    return {
        "book": name,
        "data_quality": quality,
        "equity_entries": freq["funded_entries"],
        "entries_per_week": freq["entries_per_week"],
        "zero_week_share": freq["zero_week_share"],
        "net_sharpe": metrics["net_sharpe"],
        "excess_sharpe": metrics["excess_sharpe"],
        "session_cagr": metrics["session_cagr"],
        "calendar_cagr": metrics["calendar_cagr"],
        "max_drawdown": metrics["max_drawdown"],
        "annual_vol": metrics["annual_vol"],
        "calmar": metrics["calmar"],
        "sortino": metrics["sortino"],
        "avg_cash": float(daily["cash_weight_marked"].mean()) if "cash_weight_marked" in daily else float(daily["cash_weight"].mean()),
        "avg_physical_cash": float(daily["cash_weight"].mean()) if "cash_weight" in daily else np.nan,
        "avg_deployable_cash": float(daily["deployable_cash_weight"].mean()) if "deployable_cash_weight" in daily else np.nan,
        "avg_equity_exposure": float(daily["equity_exposure"].mean()) if "equity_exposure" in daily else np.nan,
        "avg_etf_exposure": float(daily["defensive_exposure"].mean()) if "defensive_exposure" in daily else np.nan,
        "stress_sr": result.get("stress"),
        "double_sr": result.get("double"),
        "delay_sr": result.get("delay"),
        "event_expectancy": expectancy,
        "fees": result.get("fees"),
        "interest": result.get("interest"),
        "spy_beta": model["beta"],
        "spy_alpha": model["alpha_ann"],
        "gate_verdict": verdict if expectancy is not None else "INCOMPLETE",
        **{f"gate_{key}": value for key, value in gates.items()},
    }


def attribute(book, inputs, allocation_equity, risk_scale=None):
    ledger = attribute_combined_events(
        inputs["plans"],
        inputs["calendar"],
        inputs["panels"]["open"],
        inputs["scale"],
        allocation_equity,
        book["daily"]["nav_start"],
        risk_scale=risk_scale,
        signal_dates=        inputs["signal_dates"],
        holdings=book["holdings"],
        trades=book["trades"],
    )
    equity_cols = inputs["used"]
    etf_cols = [column for column in book["holdings"].columns if column not in equity_cols]
    sleeve = sleeve_pnl_from_holdings(book["holdings"], inputs["opens"], equity_cols, etf_cols)
    trades = book["trades"]
    equity_fees = 0.0
    etf_fees = 0.0
    if trades is not None and not trades.empty:
        equity_fees = float(trades.loc[trades["ticker"].isin(equity_cols), "fee"].sum())
        etf_fees = float(trades.loc[trades["ticker"].isin(etf_cols), "fee"].sum())
    nav_change = float(book["ending_nav"] - 100_000.0)
    recon = reconcile_book(
        sleeve["equity_gross"] - equity_fees,
        sleeve["etf_gross"] - etf_fees,
        book["interest"],
        nav_change,
    )
    event_gap = float(ledger["net_pnl"].sum() - (sleeve["equity_gross"] - equity_fees)) if not ledger.empty else np.nan
    recon["event_gap"] = event_gap
    recon["event_reconciled"] = bool(np.isfinite(event_gap) and abs(event_gap) <= 250.0)
    return ledger, recon


def run_stress(sim_fn):
    base = sim_fn(1.0, 0, True, 0.005)
    return {
        "base": base,
        "stress": annualized_sharpe(sim_fn(1.5, 0, True, 0.005)["daily"]["net_ret"]),
        "double": annualized_sharpe(sim_fn(2.0, 0, True, 0.005)["daily"]["net_ret"]),
        "delay": annualized_sharpe(sim_fn(1.0, 1, True, 0.005)["daily"]["net_ret"]),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "event_v81" / "run_001")
    args = parser.parse_args()
    out = args.out if not args.out.exists() else _next_out(args.out)
    out.mkdir(parents=True, exist_ok=False)
    REPORT.mkdir(parents=True, exist_ok=True)

    print("load", flush=True)
    inputs = load_research_inputs()
    calendar = inputs["calendar"]
    used = inputs["used"]
    etf_names = inputs["etf_names"]
    opens = inputs["opens"]
    costs = cost_map(used, etf_names)
    known = inputs["known_rates"]

    print("phase zero reproduction", flush=True)
    zero_alloc = pd.DataFrame({"equity": 1.0, "defensive": 0.0}, index=calendar)
    empty_etf = pd.DataFrame(0.0, index=calendar, columns=etf_names)
    equity_opens = combined_opens(inputs["panels"], used, inputs["opens_full"], etf_names, calendar)
    v72_4 = simulate_combined_account(equity_opens, inputs["equity_weights"], empty_etf, zero_alloc, costs, cash_rate=known)
    alloc_share, _, _ = equal_risk_allocation(inputs["equity_returns"], inputs["share_returns"], extra_lag=1)
    v81_1_legacy = simulate_combined_account(opens, inputs["equity_weights"], inputs["etf_targets"], alloc_share, costs, cash_rate=known)
    v8_daily = pd.read_csv(ROOT / "outputs/event_v72/run_001/daily.csv", index_col=0, parse_dates=True)
    repro = {
        "v72_4_sharpe": performance_metrics(v72_4["daily"]["net_ret"], inputs["risk_free"])["net_sharpe"],
        "v72_4_path_gap": float((v72_4["daily"]["net_ret"] - v8_daily["V72_4"]).abs().max()),
        "v8_1_sharpe": performance_metrics(v81_1_legacy["daily"]["net_ret"], inputs["risk_free"])["net_sharpe"],
        "v8_1_path_gap": float((v81_1_legacy["daily"]["net_ret"] - v8_daily["V72_2"]).abs().max()),
        "v8_0_path_gap": None,
    }
    v8_0 = simulate_combined_account(opens, inputs["equity_weights"], inputs["etf_targets"], alloc_share, costs)
    repro["v8_0_path_gap"] = float((v8_0["daily"]["net_ret"] - v8_daily["V72_1"]).abs().max())
    print(repro, flush=True)

    # V8_7 reproduction with the frozen V8 proxy path.
    alloc_constant, _, _ = equal_risk_allocation(inputs["equity_returns"], inputs["constant_returns"], extra_lag=1)
    proxy = 1.0 - alloc_constant.sum(axis=1)
    extra = idle_increment_path(alloc_constant, inputs["equity_returns"], inputs["constant_returns"], proxy)
    v8_7 = simulate_book(opens, inputs["equity_weights"], inputs["etf_targets"], alloc_constant, costs, extra_defensive=extra)
    v8_7_cash = simulate_book(opens, inputs["equity_weights"], inputs["etf_targets"], alloc_constant, costs, cash_rate=known, extra_defensive=extra)
    published = pd.read_csv(ROOT / "reports/event_v8/STRATEGY_COMPARISON.csv").set_index("book")
    repro["v8_7_sharpe"] = annualized_sharpe(v8_7["daily"]["net_ret"])
    repro["v8_7_cash_sharpe"] = annualized_sharpe(v8_7_cash["daily"]["net_ret"])
    repro["v8_7_gap"] = abs(repro["v8_7_sharpe"] - float(published.loc["V8_7", "net_sharpe"]))
    repro["v8_7_cash_gap"] = abs(repro["v8_7_cash_sharpe"] - float(published.loc["V8_7_CASH", "net_sharpe"]))
    print("v8_7 repro", repro["v8_7_gap"], repro["v8_7_cash_gap"], flush=True)

    # Isolated constant-weight diagnostic on the original combination.
    constant_book = simulate_physical_book(
        opens, inputs["equity_weights"], inputs["etf_targets"], alloc_constant, costs, cash_rate=known, mode="combination"
    )
    share_book = simulate_physical_book(
        opens, inputs["equity_weights"], inputs["etf_targets"], alloc_share, costs, cash_rate=known, mode="combination"
    )
    isolated = {
        "share_sharpe": performance_metrics(share_book["daily"]["net_ret"], inputs["risk_free"])["net_sharpe"],
        "constant_sharpe": performance_metrics(constant_book["daily"]["net_ret"], inputs["risk_free"])["net_sharpe"],
        "share_cagr": performance_metrics(share_book["daily"]["net_ret"], inputs["risk_free"])["session_cagr"],
        "constant_cagr": performance_metrics(constant_book["daily"]["net_ret"], inputs["risk_free"])["session_cagr"],
    }
    print("isolated etf accounting", isolated, flush=True)

    books = {}
    ledgers = {}
    recons = {}

    def simulate_variant(allocation, mode, cash, multiplier=1.0, delay=0, haircut=0.005, equity_returns=None, defensive_returns=None):
        return simulate_physical_book(
            opens,
            inputs["equity_weights"],
            inputs["etf_targets"] if mode != "equity" else empty_etf,
            allocation,
            cost_map(used, etf_names, multiplier),
            cash_rate=known if cash else None,
            haircut=haircut,
            delay_bars=delay,
            mode="combination" if mode == "equity" else mode,
            equity_returns=inputs["equity_returns"] if equity_returns is None else equity_returns,
            defensive_returns=inputs["share_returns"] if defensive_returns is None else defensive_returns,
        )

    specs = {
        "V81_0": (zero_alloc, "equity", True),
        "V81_1": (alloc_share, "combination", True),
        "V81_2": (alloc_share, "combination", False),
        "V81_3": (alloc_share, "idle_proxy", True),
        "V81_4": (alloc_share, "idle_physical", True),
    }

    rows = []
    for name, (allocation, mode, cash) in specs.items():
        print(name, flush=True)

        def factory(multiplier, delay, use_cash, haircut, allocation=allocation, mode=mode):
            return simulate_variant(allocation, mode, use_cash, multiplier, delay, haircut)

        stressed = run_stress(lambda m, d, c, h: factory(m, d, cash if name != "V81_2" else False, h))
        # V81_2 stress stays on zero yield. Other books stress the cash path.
        if name == "V81_2":
            stressed = run_stress(lambda m, d, c, h: factory(m, d, False, h))
        book = stressed["base"]
        book["stress"] = stressed["stress"]
        book["double"] = stressed["double"]
        book["delay"] = stressed["delay"]
        alloc_equity = allocation["equity"]
        ledger, recon = attribute(book, inputs, alloc_equity, book["risk_scale"])
        books[name] = book
        ledgers[name] = ledger
        recons[name] = recon
        rows.append(score_book(name, book, inputs["risk_free"], ledger, inputs["spy"], inputs["quality"]))
        print(name, rows[-1]["net_sharpe"], rows[-1]["session_cagr"], recon, flush=True)

    comparison = pd.DataFrame(rows)
    comparison.to_csv(out / "comparison.csv", index=False)
    comparison.to_csv(REPORT / "STRATEGY_COMPARISON.csv", index=False)
    pd.DataFrame({name: book["daily"]["net_ret"] for name, book in books.items()}).to_csv(out / "daily.csv")

    # Cash proxy audit on the corrected combination.
    base = books["V81_1"]["daily"]
    # The terminal session is liquidated, so its cash weight is not an investable-session observation.
    audit_index = calendar[:-1]
    proxy_series = pd.Series(legacy_sleeve_proxy(alloc_share["equity"], alloc_share["defensive"]), index=calendar).loc[audit_index]
    audit = cash_difference_summary(proxy_series, base.loc[audit_index, "cash_weight"], base.loc[audit_index, "deployable_cash_weight"])
    audit_frame = pd.DataFrame(
        {
            "legacy_proxy": proxy_series,
            "physical_cash": base.loc[audit_index, "cash_weight"],
            "deployable_cash": base.loc[audit_index, "deployable_cash_weight"],
            "equity_allocation": alloc_share.loc[audit_index, "equity"],
            "defensive_allocation": alloc_share.loc[audit_index, "defensive"],
            "equity_exposure": base.loc[audit_index, "equity_exposure"],
            "defensive_exposure": base.loc[audit_index, "defensive_exposure"],
        }
    )
    audit_frame.to_csv(out / "cash_audit.csv")

    bridge = []
    for name, recon in recons.items():
        bridge.append({"book": name, **recon})
    pd.DataFrame(bridge).to_csv(REPORT / "ACCOUNTING_BRIDGE.csv", index=False)
    pd.DataFrame(bridge).to_csv(out / "accounting_bridge.csv", index=False)

    for name, ledger in ledgers.items():
        ledger.to_csv(out / f"events_{name}.csv", index=False)

    (out / "reproduction.json").write_text(json.dumps({"reproduction": repro, "isolated_etf": isolated, "cash_audit": audit}, indent=2, default=float))

    write_reports(comparison, audit, isolated, repro, recons, ledgers, books)
    print(comparison[["book", "net_sharpe", "session_cagr", "avg_physical_cash", "equity_entries", "event_expectancy"]].to_string(index=False))
    print("wrote", out)


def write_reports(comparison, audit, isolated, repro, recons, ledgers, books):
    REPORT.mkdir(parents=True, exist_ok=True)
    cash_lines = [
        "# Cash proxy audit",
        "",
        "The legacy proxy is `1 - equity allocation - defensive allocation`.",
        "Physical cash is the account cash balance divided by NAV after the session rebalance.",
        "",
        f"- Mean legacy proxy: {audit['mean_proxy']:.4%}",
        f"- Mean physical cash: {audit['mean_physical']:.4%}",
        f"- Mean deployable cash: {audit['mean_deployable']:.4%}",
        f"- Mean gap, physical minus proxy: {audit['mean_gap']:.4%}",
        f"- Median gap: {audit['median_gap']:.4%}",
        f"- Maximum gap: {audit['max_gap']:.4%}",
        f"- 5th percentile gap: {audit['p05_gap']:.4%}",
        f"- 95th percentile gap: {audit['p95_gap']:.4%}",
        f"- Days the proxy understated physical cash: {audit['days_proxy_understates']} of {audit['observations']}",
        "",
        "The synthetic case remains the unit-test reference: equity allocation 40%, ETF allocation 60%, equity sleeve half invested, ETF sleeve fully invested. The proxy is 0% and physical cash is 20%.",
    ]
    (REPORT / "CASH_PROXY_AUDIT.md").write_text("\n".join(cash_lines) + "\n")

    event_lines = ["# Event attribution", ""]
    for name, ledger in ledgers.items():
        funded = int((ledger["applied_notional"] > 1e-8).sum()) if not ledger.empty else 0
        expectancy = funded_expectancy(ledger)
        event_lines.append(
            f"- {name}: funded events {funded}, expectancy {expectancy if expectancy is not None else 'INCOMPLETE'}, reconciliation gap {recons[name]['gap']:.4f}, event gap {recons[name]['event_gap']}"
        )
    event_lines.append("")
    event_lines.append("Frequency and expectancy are taken from each book's applied ledger. Benchmark counts are not inherited.")
    (REPORT / "EVENT_ATTRIBUTION.md").write_text("\n".join(event_lines) + "\n")

    v1 = comparison.set_index("book").loc["V81_1"]
    v4 = comparison.set_index("book").loc["V81_4"]
    decision = f"""# Event Alpha V8.1 Decision

Phase-zero reproduction gaps: V72_4 path {repro['v72_4_path_gap']}, V8_1 path {repro['v8_1_path_gap']}, V8_7 Sharpe gap {repro['v8_7_gap']}, V8_7 cash Sharpe gap {repro['v8_7_cash_gap']}.

Share-account ETF risk inputs produced V81_1 Sharpe {isolated['share_sharpe']:.6f} and CAGR {isolated['share_cagr']:.4%}. The constant-weight diagnostic produced Sharpe {isolated['constant_sharpe']:.6f} and CAGR {isolated['constant_cagr']:.4%}.

The legacy cash proxy averaged {audit['mean_proxy']:.2%}. Physical cash averaged {audit['mean_physical']:.2%}. The proxy understated cash on {audit['days_proxy_understates']} sessions. Mean gap {audit['mean_gap']:.2%}.

V81_1 cash-inclusive combination: Sharpe {v1['net_sharpe']:.4f}, excess Sharpe {v1['excess_sharpe']:.4f}, CAGR {v1['session_cagr']:.2%}, drawdown {v1['max_drawdown']:.2%}.

V81_4 physical idle deployment: Sharpe {v4['net_sharpe']:.4f}, CAGR {v4['session_cagr']:.2%}.

V8.1 corrects measurement. It does not authorize promotion. V9 construction is evaluated only after this correction is committed.
"""
    (REPORT / "DECISION.md").write_text(decision)


if __name__ == "__main__":
    main()
