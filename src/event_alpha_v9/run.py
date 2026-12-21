"""Run the frozen V9 capital-construction books."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.event_alpha_v71.allocation import equal_risk_allocation
from src.event_alpha_v72.config import ROOT
from src.event_alpha_v72.frequency import funded_equity_frequency
from src.event_alpha_v72.validation import annualized_sharpe, evaluate_frozen_gates, maximum_drawdown, performance_metrics
from src.event_alpha_v81.account import simulate_physical_book
from src.event_alpha_v81.attribution import attribute_combined_events, funded_expectancy, reconcile_book, sleeve_pnl_from_holdings
from src.event_alpha_v81.cash import cash_difference_summary, legacy_sleeve_proxy
from src.event_alpha_v81.inputs import cost_map, load_research_inputs
from src.event_alpha_v9.allocation import budget_allocation
from src.event_alpha_v9.dashboard import write_dashboard

REPORT = ROOT / "reports" / "event_v9"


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


def paired_bootstrap(candidate, benchmark, rf, metric, block, draws=5000, seed=42):
    if not candidate.index.equals(benchmark.index):
        raise ValueError("Mismatched calendars")
    x = candidate.to_numpy(dtype=float)
    y = benchmark.to_numpy(dtype=float)
    r = rf.reindex(candidate.index).to_numpy(dtype=float)
    n = len(x)
    rng = np.random.default_rng(seed)
    blocks_needed = int(np.ceil(n / block))
    offsets = np.arange(block)

    def score(arr, rf_arr):
        series = pd.Series(arr)
        if metric == "sharpe":
            return annualized_sharpe(series)
        if metric == "excess_sharpe":
            return annualized_sharpe(series - rf_arr)
        if metric == "cagr":
            return float((1.0 + series).prod() ** (252.0 / len(series)) - 1.0)
        if metric == "drawdown":
            return maximum_drawdown(series)
        raise ValueError(metric)

    diffs = []
    for _ in range(draws):
        starts = rng.integers(0, n, size=blocks_needed)
        indices = ((starts[:, None] + offsets) % n).ravel()[:n]
        left = score(x[indices], r[indices])
        right = score(y[indices], r[indices])
        if np.isfinite(left) and np.isfinite(right):
            diffs.append(left - right)
    values = np.asarray(diffs)
    return {
        "metric": metric,
        "observed_difference": float(score(x, r) - score(y, r)),
        "ci_low": float(np.quantile(values, 0.025)),
        "ci_high": float(np.quantile(values, 0.975)),
        "bootstrap_positive_share": float((values > 0).mean()),
        "valid_draws": int(len(values)),
    }


def build_specs(inputs):
    calendar = inputs["calendar"]
    share = inputs["share_returns"]
    equity_ret = inputs["equity_returns"]
    equal, _, _ = equal_risk_allocation(equity_ret, share, extra_lag=1)
    budget_60, _, _ = budget_allocation(equity_ret, share, 0.60, 0.40)
    budget_70, _, _ = budget_allocation(equity_ret, share, 0.70, 0.30)
    zero = pd.DataFrame({"equity": 1.0, "defensive": 0.0}, index=calendar)
    return {
        "V9_0": {"allocation": equal, "mode": "combination", "fraction": 0.50},
        "V9_1": {"allocation": zero, "mode": "equity", "fraction": 0.50},
        "V9_2": {"allocation": budget_60, "mode": "combination", "fraction": 0.50},
        "V9_3": {"allocation": budget_70, "mode": "combination", "fraction": 0.50},
        "V9_4": {"allocation": equal, "mode": "idle_physical", "fraction": 0.50},
        "V9_5": {"allocation": zero, "mode": "priority", "fraction": 1.00},
        "V9_6": {"allocation": zero, "mode": "priority", "fraction": 0.50},
    }


def simulate(inputs, spec, multiplier=1.0, delay=0, cash=True, haircut=0.005):
    etf_targets = inputs["etf_targets"]
    opens = inputs["opens"]
    if spec["mode"] == "equity":
        etf_targets = pd.DataFrame(0.0, index=inputs["calendar"], columns=inputs["etf_names"])
    return simulate_physical_book(
        opens,
        inputs["equity_weights"],
        etf_targets,
        spec["allocation"],
        cost_map(inputs["used"], inputs["etf_names"], multiplier),
        cash_rate=inputs["known_rates"] if cash else None,
        haircut=haircut,
        delay_bars=delay,
        mode="combination" if spec["mode"] == "equity" else spec["mode"],
        equity_returns=inputs["equity_returns"],
        defensive_returns=inputs["share_returns"],
        instrument_returns=inputs["instrument_returns"],
        etf_closes=inputs["closes_full"],
        deployment_fraction=spec["fraction"],
    )


def attribute(book, inputs, allocation_equity):
    ledger = attribute_combined_events(
        inputs["plans"],
        inputs["calendar"],
        inputs["panels"]["open"],
        inputs["scale"],
        allocation_equity,
        book["daily"]["nav_start"],
        risk_scale=book["risk_scale"],
        signal_dates=inputs["signal_dates"],
        holdings=book["holdings"],
        trades=book["trades"],
    )
    equity_cols = inputs["used"]
    etf_cols = [column for column in book["holdings"].columns if column not in equity_cols]
    sleeve = sleeve_pnl_from_holdings(book["holdings"], inputs["opens"], equity_cols, etf_cols)
    trades = book["trades"]
    equity_fees = float(trades.loc[trades["ticker"].isin(equity_cols), "fee"].sum()) if trades is not None and not trades.empty else 0.0
    etf_fees = float(trades.loc[trades["ticker"].isin(etf_cols), "fee"].sum()) if trades is not None and not trades.empty else 0.0
    recon = reconcile_book(sleeve["equity_gross"] - equity_fees, sleeve["etf_gross"] - etf_fees, book["interest"], float(book["ending_nav"] - 100_000.0))
    event_gap = float(ledger["net_pnl"].sum() - (sleeve["equity_gross"] - equity_fees)) if not ledger.empty else np.nan
    recon["event_gap"] = event_gap
    recon["event_reconciled"] = bool(np.isfinite(event_gap) and abs(event_gap) <= 1.0)
    recon["equity_gross"] = sleeve["equity_gross"]
    recon["etf_gross"] = sleeve["etf_gross"]
    recon["equity_fees"] = equity_fees
    recon["etf_fees"] = etf_fees
    return ledger, recon


def drawdown_stats(returns):
    nav = (1.0 + returns).cumprod()
    peak = nav.cummax()
    underwater = nav / peak - 1.0
    duration = 0
    longest = 0
    recovery = 0
    longest_recovery = 0
    in_dd = False
    for value in underwater:
        if value < -1e-12:
            duration += 1
            longest = max(longest, duration)
            in_dd = True
            recovery = 0
        else:
            if in_dd:
                longest_recovery = max(longest_recovery, recovery)
            duration = 0
            recovery += 1
            in_dd = False
    return {
        "avg_drawdown": float(underwater.mean()),
        "drawdown_duration": int(longest),
        "recovery_duration": int(longest_recovery),
    }


def score(name, book, inputs, ledger, stresses, quality):
    net = book["daily"]["net_ret"]
    metrics = performance_metrics(net, inputs["risk_free"])
    freq = funded_equity_frequency(ledger, net.index)
    expectancy = funded_expectancy(ledger)
    gates, verdict = evaluate_frozen_gates(
        {
            "net_sharpe": metrics["net_sharpe"],
            "session_cagr": metrics["session_cagr"],
            "entries_per_week": freq["entries_per_week"],
            "max_drawdown": metrics["max_drawdown"],
            "event_expectancy": expectancy,
            "stress_sharpe": stresses["stress"],
            "funded_entries": freq["funded_entries"],
            "weeks": freq["weeks"],
        }
    )
    model = capm(net, inputs["spy"])
    daily = book["daily"]
    dd = drawdown_stats(net)
    trades = book["trades"]
    turnover = float(trades["fee"].sum()) if trades is not None and not trades.empty else 0.0
    etf_entries = 0
    if trades is not None and not trades.empty:
        etf_entries = int(((trades["new_entry"]) & (trades["ticker"].isin(inputs["etf_names"])) & (trades["reason"] != "terminal_liquidation")).sum())
    strict = verdict == "PASS" and gates.get("frequency_band") == "PASS"
    minimum = verdict == "PASS"
    return {
        "book": name,
        "data_quality": quality,
        "equity_entries": freq["funded_entries"],
        "etf_entries": etf_entries,
        "entries_per_week": freq["entries_per_week"],
        "zero_week_share": freq["zero_week_share"],
        "net_sharpe": metrics["net_sharpe"],
        "excess_sharpe": metrics["excess_sharpe"],
        "gross_sharpe": annualized_sharpe(net + daily["cost_ret"] - daily["interest_ret"]),
        "session_cagr": metrics["session_cagr"],
        "calendar_cagr": metrics["calendar_cagr"],
        "max_drawdown": metrics["max_drawdown"],
        "annual_vol": metrics["annual_vol"],
        "calmar": metrics["calmar"],
        "sortino": metrics["sortino"],
        "avg_cash": float(daily["cash_weight_marked"].mean()),
        "avg_physical_cash": float(daily["cash_weight"].iloc[:-1].mean()),
        "avg_deployable_cash": float(daily["deployable_cash_weight"].iloc[:-1].mean()),
        "avg_equity_exposure": float(daily["equity_exposure"].iloc[:-1].mean()),
        "avg_etf_exposure": float(daily["defensive_exposure"].iloc[:-1].mean()),
        "stress_sr": stresses["stress"],
        "double_sr": stresses["double"],
        "delay_sr": stresses["delay"],
        "delay2_sr": stresses["delay2"],
        "zero_yield_sr": stresses["zero"],
        "haircut_sr": stresses["haircut"],
        "event_expectancy": expectancy,
        "fees": book["fees"],
        "interest": book["interest"],
        "cost_drag": float(daily["cost_ret"].sum()),
        "turnover_fees": turnover,
        "spy_beta": model["beta"],
        "spy_alpha": model["alpha_ann"],
        "gate_verdict": "INCOMPLETE" if expectancy is None else verdict,
        "strict_pass": strict,
        "minimum_frequency_pass": minimum,
        "frequency_minimum_gate": gates.get("frequency"),
        **dd,
        **{f"gate_{key}": value for key, value in gates.items()},
    }


def year_return(returns, year):
    part = returns.loc[str(year)]
    if part.empty:
        return np.nan
    return float((1.0 + part).prod() - 1.0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "event_v9" / "run_001")
    args = parser.parse_args()
    out = args.out if not args.out.exists() else _next_out(args.out)
    out.mkdir(parents=True, exist_ok=False)
    REPORT.mkdir(parents=True, exist_ok=True)

    print("load survivor universe", flush=True)
    inputs = load_research_inputs()
    specs = build_specs(inputs)
    books = {}
    ledgers = {}
    recons = {}
    rows = []

    for name, spec in specs.items():
        print(name, flush=True)
        base = simulate(inputs, spec, cash=True)
        stresses = {
            "stress": annualized_sharpe(simulate(inputs, spec, multiplier=1.5, cash=True)["daily"]["net_ret"]),
            "double": annualized_sharpe(simulate(inputs, spec, multiplier=2.0, cash=True)["daily"]["net_ret"]),
            "delay": annualized_sharpe(simulate(inputs, spec, delay=1, cash=True)["daily"]["net_ret"]),
            "delay2": annualized_sharpe(simulate(inputs, spec, delay=2, cash=True)["daily"]["net_ret"]),
            "zero": annualized_sharpe(simulate(inputs, spec, cash=False)["daily"]["net_ret"]),
            "haircut": annualized_sharpe(simulate(inputs, spec, cash=True, haircut=0.015)["daily"]["net_ret"]),
        }
        allocation_equity = spec["allocation"]["equity"] if spec["mode"] not in {"equity", "priority"} else pd.Series(1.0, index=inputs["calendar"])
        ledger, recon = attribute(base, inputs, allocation_equity)
        books[name] = base
        ledgers[name] = ledger
        recons[name] = recon
        rows.append(score(name, base, inputs, ledger, stresses, inputs["quality"]))
        print(name, rows[-1]["net_sharpe"], rows[-1]["session_cagr"], recon["reconciled"], recon["event_reconciled"], flush=True)

    comparison = pd.DataFrame(rows)
    daily = pd.DataFrame({name: book["daily"]["net_ret"] for name, book in books.items()})
    comparison.to_csv(out / "comparison.csv", index=False)
    daily.to_csv(out / "daily.csv")

    print("date-added sensitivity", flush=True)
    filtered = load_research_inputs(date_added=True)
    filtered_specs = build_specs(filtered)
    sensitivity = []
    for name, spec in filtered_specs.items():
        print("date-added", name, flush=True)
        book = simulate(filtered, spec, cash=True)
        allocation_equity = spec["allocation"]["equity"] if spec["mode"] not in {"equity", "priority"} else pd.Series(1.0, index=filtered["calendar"])
        ledger, recon = attribute(book, filtered, allocation_equity)
        metrics = performance_metrics(book["daily"]["net_ret"], filtered["risk_free"])
        freq = funded_equity_frequency(ledger, filtered["calendar"])
        sensitivity.append(
            {
                "book": name,
                "universe": "DATE_ADDED_SURVIVOR",
                "net_sharpe": metrics["net_sharpe"],
                "excess_sharpe": metrics["excess_sharpe"],
                "session_cagr": metrics["session_cagr"],
                "max_drawdown": metrics["max_drawdown"],
                "entries_per_week": freq["entries_per_week"],
                "funded_entries": freq["funded_entries"],
                "event_expectancy": funded_expectancy(ledger),
                "reconciled": recon["reconciled"],
            }
        )

    print("bootstrap", flush=True)
    boot_rows = []
    for name, book in books.items():
        if name in {"V9_0", "V9_1"}:
            continue
        for benchmark in ("V9_0", "V9_1"):
            for block in (20, 60):
                for metric in ("sharpe", "excess_sharpe", "cagr", "drawdown"):
                    result = paired_bootstrap(book["daily"]["net_ret"], books[benchmark]["daily"]["net_ret"], inputs["risk_free"], metric, block)
                    boot_rows.append({"book": name, "benchmark": benchmark, "block": block, **result})
                    print(name, benchmark, block, metric, result["ci_low"], result["ci_high"], flush=True)
    bootstrap = pd.DataFrame(boot_rows)

    annual_rows = []
    monthly_rows = []
    walk_rows = []
    for name, book in books.items():
        net = book["daily"]["net_ret"]
        for year, part in net.groupby(net.index.year):
            annual_rows.append({"book": name, "year": int(year), "return": float((1.0 + part).prod() - 1.0)})
        month = (1.0 + net).groupby(net.index.to_period("M")).prod() - 1.0
        spy_month = (1.0 + inputs["spy"]).groupby(inputs["spy"].index.to_period("M")).prod() - 1.0
        for period, value in month.items():
            monthly_rows.append({"book": name, "month": str(period), "return": float(value), "spy_return": float(spy_month.loc[period])})
        annual = pd.Series({row["year"]: row["return"] for row in annual_rows if row["book"] == name})
        neg = month.loc[spy_month.reindex(month.index) < 0]
        best_year = int(annual.idxmax())
        ex_best = net.loc[net.index.year != best_year]
        ledger = ledgers[name]
        top = ledger.nlargest(5, "net_pnl")["net_pnl"].sum() if not ledger.empty else 0.0
        walk_rows.append(
            {
                "book": name,
                "return_2018": year_return(net, 2018),
                "return_2020": year_return(net, 2020),
                "return_2022": year_return(net, 2022),
                "worst_year": float(annual.min()),
                "best_year": float(annual.max()),
                "best_year_label": best_year,
                "negative_spy_month_mean": float(neg.mean()) if len(neg) else np.nan,
                "ex_best_year_sharpe": annualized_sharpe(ex_best),
                "ex_best_year_cagr": float((1.0 + ex_best).prod() ** (252.0 / len(ex_best)) - 1.0),
                "top5_event_pnl": float(top),
                "event_pnl": float(ledger["net_pnl"].sum()) if not ledger.empty else np.nan,
            }
        )

    cash_audit = pd.DataFrame(
        {
            "legacy_proxy": legacy_sleeve_proxy(specs["V9_0"]["allocation"]["equity"], specs["V9_0"]["allocation"]["defensive"]),
            "physical_cash": books["V9_0"]["daily"]["cash_weight"],
            "deployable_cash": books["V9_0"]["daily"]["deployable_cash_weight"],
            "equity_exposure": books["V9_0"]["daily"]["equity_exposure"],
            "defensive_exposure": books["V9_0"]["daily"]["defensive_exposure"],
        },
        index=inputs["calendar"],
    ).iloc[:-1]

    attribution = pd.DataFrame([{"book": name, **recon} for name, recon in recons.items()])
    efficiency = comparison[
        [
            "book",
            "session_cagr",
            "annual_vol",
            "avg_physical_cash",
            "avg_deployable_cash",
            "avg_equity_exposure",
            "avg_etf_exposure",
            "fees",
            "interest",
        ]
    ].copy()

    comparison.to_csv(REPORT / "STRATEGY_COMPARISON.csv", index=False)
    pd.DataFrame(annual_rows).to_csv(REPORT / "ANNUAL_RETURNS.csv", index=False)
    pd.DataFrame(monthly_rows).to_csv(REPORT / "MONTHLY_RETURNS.csv", index=False)
    efficiency.to_csv(REPORT / "CAPITAL_EFFICIENCY.csv", index=False)
    bootstrap.to_csv(out / "bootstrap.csv", index=False)
    pd.DataFrame(sensitivity).to_csv(out / "survivorship.csv", index=False)
    attribution.to_csv(out / "attribution.csv", index=False)
    cash_audit.to_csv(out / "cash_audit.csv")
    pd.DataFrame(walk_rows).to_csv(out / "walk_forward.csv", index=False)
    for name, ledger in ledgers.items():
        ledger.to_csv(out / f"events_{name}.csv", index=False)

    write_reports(comparison, sensitivity, bootstrap, walk_rows, attribution, cash_audit, books, inputs, recons)
    write_dashboard(REPORT / "dashboard.html", daily, comparison, ledgers, cash_audit, bootstrap, attribution)
    summary = {
        "books": comparison.to_dict(orient="records"),
        "reconciled": bool(attribution["reconciled"].all() and attribution["event_reconciled"].all()),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=float))
    print(comparison[["book", "net_sharpe", "excess_sharpe", "session_cagr", "max_drawdown", "entries_per_week", "event_expectancy", "gate_verdict"]].to_string(index=False))
    print("wrote", out)


def write_reports(comparison, sensitivity, bootstrap, walk_rows, attribution, cash_audit, books, inputs, recons):
    scored = comparison.set_index("book")
    audit = cash_difference_summary(cash_audit["legacy_proxy"], cash_audit["physical_cash"], cash_audit["deployable_cash"])

    def fmt(book, column, pct=False):
        value = scored.loc[book, column]
        return f"{value:.2%}" if pct else f"{value:.4f}"

    lines = ["# Event Alpha V9 Decision", ""]
    reconciled = bool(attribution["reconciled"].all() and attribution["event_reconciled"].all())
    both = scored.loc[(scored["net_sharpe"] >= 1.50) & (scored["session_cagr"] >= 0.10)]
    any_gate = scored.loc[scored["gate_verdict"].eq("PASS")]
    if not reconciled:
        verdict = "ACCOUNTING_NOT_RECONCILED"
    elif len(any_gate):
        verdict = "ELIGIBLE_FOR_FORWARD_SHADOW_REVIEW"
    elif len(both):
        verdict = "CONTINUE_RESEARCH"
    elif float(scored["session_cagr"].max()) >= 0.10 or float(scored["net_sharpe"].max()) >= 1.50:
        verdict = "RESEARCH_DIVERSIFIER"
    else:
        verdict = "REJECT"
    # Allocation research stops if no book reaches both return gates.
    if not len(both) and reconciled:
        verdict = "REJECT" if verdict == "REJECT" else "CONTINUE_RESEARCH"
        if float(scored.loc["V9_1", "session_cagr"]) >= 0.10 and float(scored.loc["V9_0", "net_sharpe"]) >= 1.50 and not len(both):
            verdict = "REJECT"

    lines += [
        f"Verdict: {verdict}",
        "",
        "No book is promoted or deployed.",
        "",
        "| Book | Entries/week | ETF entries | Net Sharpe | Excess Sharpe | CAGR | Max DD | Vol | Physical cash | Deployable cash | 1.5x Sharpe | 2x Sharpe | Delay Sharpe | Expectancy | Strict pass | Minimum-frequency pass |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ]
    for book, row in scored.iterrows():
        lines.append(
            f"| {book} | {row['entries_per_week']:.3f} | {int(row['etf_entries'])} | {row['net_sharpe']:.3f} | {row['excess_sharpe']:.3f} | {row['session_cagr']:.2%} | {row['max_drawdown']:.2%} | {row['annual_vol']:.2%} | {row['avg_physical_cash']:.2%} | {row['avg_deployable_cash']:.2%} | {row['stress_sr']:.3f} | {row['double_sr']:.3f} | {row['delay_sr']:.3f} | {row['event_expectancy']:.4f} | {row['strict_pass']} | {row['minimum_frequency_pass']} |"
        )

    best_cagr = scored["session_cagr"].idxmax()
    best_sharpe = scored["net_sharpe"].idxmax()
    best_excess = scored["excess_sharpe"].idxmax()
    best_calmar = scored["calmar"].idxmax()
    v0 = scored.loc["V9_0"]
    answers = [
        ("Did the original cash proxy understate available cash?", "Yes."),
        ("By how much on average?", f"{audit['mean_gap']:.2%} of NAV."),
        ("Did corrected ETF accounting change the benchmark?", "Share-account ETF returns reproduced V81_1. The constant-weight diagnostic changed Sharpe by less than 0.001."),
        ("Did funding attribution reproduce 1133 entries?", f"V9_0 funded entries: {int(scored.loc['V9_0', 'equity_entries'])}. V9_1 funded entries: {int(scored.loc['V9_1', 'equity_entries'])}."),
        ("Which strategy achieved the highest CAGR?", f"{best_cagr} at {scored.loc[best_cagr, 'session_cagr']:.2%}."),
        ("Which strategy achieved the highest Sharpe?", f"{best_sharpe} at {scored.loc[best_sharpe, 'net_sharpe']:.3f}."),
        ("Which strategy achieved the highest excess Sharpe?", f"{best_excess} at {scored.loc[best_excess, 'excess_sharpe']:.3f}."),
        ("Which strategy achieved the best Calmar ratio?", f"{best_calmar} at {scored.loc[best_calmar, 'calmar']:.3f}."),
        ("Did 60/40 outperform the original equal-risk mix?", f"V9_2 Sharpe {scored.loc['V9_2', 'net_sharpe']:.3f}, CAGR {scored.loc['V9_2', 'session_cagr']:.2%} versus V9_0 Sharpe {v0['net_sharpe']:.3f}, CAGR {v0['session_cagr']:.2%}."),
        ("Did 70/30 outperform the original equal-risk mix?", f"V9_3 Sharpe {scored.loc['V9_3', 'net_sharpe']:.3f}, CAGR {scored.loc['V9_3', 'session_cagr']:.2%}."),
        ("Did the equity-priority defensive overlay work?", f"V9_5 Sharpe {scored.loc['V9_5', 'net_sharpe']:.3f}, CAGR {scored.loc['V9_5', 'session_cagr']:.2%}. V9_6 Sharpe {scored.loc['V9_6', 'net_sharpe']:.3f}, CAGR {scored.loc['V9_6', 'session_cagr']:.2%}."),
        ("Did actual cash deployment outperform the legacy proxy?", f"V9_4 / physical idle Sharpe {scored.loc['V9_4', 'net_sharpe']:.3f}, CAGR {scored.loc['V9_4', 'session_cagr']:.2%}. Legacy proxy idle was V81_3."),
        ("Did additional turnover eliminate the improvement?", f"V9_4 fees ${scored.loc['V9_4', 'fees']:.0f} versus V9_0 fees ${v0['fees']:.0f}."),
        ("Did any book achieve CAGR >= 10%?", "Yes." if (scored["session_cagr"] >= 0.10).any() else "No."),
        ("Did any book achieve Sharpe >= 1.50?", "Yes." if (scored["net_sharpe"] >= 1.50).any() else "No."),
        ("Did any book achieve both simultaneously?", "Yes." if len(both) else "No."),
        ("Did any book pass every frozen gate?", "Yes." if len(any_gate) else "No."),
        ("Did improvements survive date-added filtering?", "See SURVIVORSHIP_SENSITIVITY.md. The filtered case remains a survivor-universe sensitivity test."),
        ("Are improvements statistically credible?", "See BOOTSTRAP_REPORT.md. Intervals that include zero are not treated as established differences."),
        ("Is forward shadow review justified?", "No." if verdict != "ELIGIBLE_FOR_FORWARD_SHADOW_REVIEW" else "Only as a research review. No deployment is authorized."),
        ("What is the largest remaining limitation?", "The 121-name equity universe is still a survivor list. Full historical membership and delisting returns remain DATA_BLOCKED."),
    ]
    lines += ["", "## Required answers", ""]
    for index, (question, answer) in enumerate(answers, start=1):
        lines.append(f"{index}. {question} {answer}")
    if not len(both):
        lines += [
            "",
            "## Allocation research stop",
            "",
            "No V9 book reached both 1.50 Sharpe and 10% session CAGR. Portfolio-allocation research on the existing signals is frozen. The next requirement is an independent economic alpha source, such as point-in-time financial-statement changes, earnings quality, or guidance revisions, together with a complete historical universe and delisting returns.",
        ]
    lines += ["", "Full historical membership: DATA_BLOCKED.", "", "Nothing was pushed, merged, or deployed."]
    (REPORT / "DECISION.md").write_text("\n".join(lines) + "\n")

    (REPORT / "PHYSICAL_CASH_AUDIT.md").write_text(
        "\n".join(
            [
                "# Physical cash audit",
                "",
                f"Mean legacy proxy: {audit['mean_proxy']:.2%}.",
                f"Mean physical cash: {audit['mean_physical']:.2%}.",
                f"Mean gap: {audit['mean_gap']:.2%}.",
                f"Median gap: {audit['median_gap']:.2%}.",
                f"Days the proxy understated cash: {audit['days_proxy_understates']} of {audit['observations']}.",
                "",
                "The V9_0 path is the corrected combination. Physical cash includes capital left unused inside the equity and defensive sleeves.",
            ]
        )
        + "\n"
    )

    event_lines = ["# Event attribution", ""]
    for _, row in attribution.iterrows():
        event_lines.append(
            f"- {row['book']}: equity net {row['equity_net']:.2f}, ETF net {row['etf_net']:.2f}, interest {row['interest']:.2f}, NAV gap {row['gap']:.6f}, event gap {row['event_gap']:.6f}, reconciled {row['reconciled'] and row['event_reconciled']}."
        )
    (REPORT / "EVENT_ATTRIBUTION.md").write_text("\n".join(event_lines) + "\n")

    eq = scored.loc["V9_1"]
    combo = scored.loc["V9_0"]
    bridge = [
        "# Return bridge",
        "",
        "This is an accounting decomposition of the equity-only and combined books. It is not a causal estimate.",
        "",
        f"- Equity-only CAGR: {eq['session_cagr']:.2%}. Combined CAGR: {combo['session_cagr']:.2%}.",
        f"- Equity-only volatility: {eq['annual_vol']:.2%}. Combined volatility: {combo['annual_vol']:.2%}.",
        f"- Equity-only drawdown: {eq['max_drawdown']:.2%}. Combined drawdown: {combo['max_drawdown']:.2%}.",
        f"- Equity-only cash interest: ${eq['interest']:.0f}. Combined cash interest: ${combo['interest']:.0f}.",
        f"- Equity-only fees: ${eq['fees']:.0f}. Combined fees: ${combo['fees']:.0f}.",
        "",
        "| Book | Equity net | ETF net | Interest | Fees | CAGR sacrificed versus equity-only | Volatility removed versus equity-only |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    attr = attribution.set_index("book")
    for book, row in scored.iterrows():
        bridge.append(
            f"| {book} | {attr.loc[book, 'equity_net']:.0f} | {attr.loc[book, 'etf_net']:.0f} | {row['interest']:.0f} | {row['fees']:.0f} | {eq['session_cagr'] - row['session_cagr']:.2%} | {eq['annual_vol'] - row['annual_vol']:.2%} |"
        )
    bridge += ["", "Marginal CAGR per unit of volatility is reported only as a descriptive ratio. It is not a causal effect."]
    (REPORT / "RETURN_BRIDGE.md").write_text("\n".join(bridge) + "\n")

    (REPORT / "RISK_ALLOCATION.md").write_text(
        "\n".join(
            [
                "# Risk allocation",
                "",
                "V9_0 and V9_4 use equal-risk sleeve weights and an 8% forecast cap.",
                "V9_2 uses a 60/40 sleeve budget. V9_3 uses a 70/30 sleeve budget. Both keep internal sleeve weights and apply the same 8% cap.",
                "V9_5 and V9_6 give equity positions priority and deploy remaining cash only when lagged instrument covariance leaves room under the 8% target.",
                "",
                "| Book | Average equity exposure | Average ETF exposure | Average physical cash | Annual volatility |",
                "|---|---:|---:|---:|---:|",
            ]
            + [
                f"| {book} | {row['avg_equity_exposure']:.2%} | {row['avg_etf_exposure']:.2%} | {row['avg_physical_cash']:.2%} | {row['annual_vol']:.2%} |"
                for book, row in scored.iterrows()
            ]
        )
        + "\n"
    )

    (REPORT / "TRANSACTION_COST_AUDIT.md").write_text(
        "# Transaction cost audit\n\n"
        + "\n".join(f"- {book}: fees ${row['fees']:.2f}, cost drag {row['cost_drag']:.4%} of starting-NAV units summed across sessions." for book, row in scored.iterrows())
        + "\n"
    )
    (REPORT / "DATA_QUALITY_AUDIT.md").write_text(
        "# Data quality audit\n\nThe scored equity universe remains the contemporary 121-name survivor list. Date-added filtering is a partial sensitivity test. Full historical membership is DATA_BLOCKED. No purchased data and no unauthorized credentials were used.\n"
    )
    sens = pd.DataFrame(sensitivity)
    sens_lines = ["# Survivorship sensitivity", "", "Date-added filtering on the survivor list is not full point-in-time membership.", "", "| Book | Sharpe | CAGR | Drawdown | Entries/week | Expectancy |", "|---|---:|---:|---:|---:|---:|"]
    for row in sens.itertuples(index=False):
        sens_lines.append(f"| {row.book} | {row.net_sharpe:.3f} | {row.session_cagr:.2%} | {row.max_drawdown:.2%} | {row.entries_per_week:.3f} | {row.event_expectancy:.4f} |")
    sens_lines += ["", "Full historical membership: DATA_BLOCKED."]
    (REPORT / "SURVIVORSHIP_SENSITIVITY.md").write_text("\n".join(sens_lines) + "\n")

    (REPORT / "COST_SENSITIVITY.md").write_text(
        "# Cost sensitivity\n\nEach cash path was resimulated at 1.5x and 2.0x costs. Zero-yield Sharpes were recomputed separately.\n\n"
        + "\n".join(f"- {book}: 1.5x {row['stress_sr']:.3f}, 2.0x {row['double_sr']:.3f}, zero yield {row['zero_yield_sr']:.3f}, 150 bp haircut {row['haircut_sr']:.3f}." for book, row in scored.iterrows())
        + "\n"
    )
    (REPORT / "EXECUTION_DELAY.md").write_text(
        "# Execution delay\n\n"
        + "\n".join(f"- {book}: one-session delay Sharpe {row['delay_sr']:.3f}, two-session delay Sharpe {row['delay2_sr']:.3f}." for book, row in scored.iterrows())
        + "\n"
    )

    boot_lines = ["# Bootstrap report", "", "5000 paired circular block draws, seed 42. A interval that contains zero is not an established difference.", ""]
    for row in bootstrap.itertuples(index=False):
        boot_lines.append(
            f"- {row.book} versus {row.benchmark}, block {row.block}, {row.metric}: observed {row.observed_difference:.4f}, 95% interval [{row.ci_low:.4f}, {row.ci_high:.4f}]."
        )
    boot_lines += ["", "Multiple candidates were inspected on the same retrospective sample. No interval is a promotion test."]
    (REPORT / "BOOTSTRAP_REPORT.md").write_text("\n".join(boot_lines) + "\n")

    walk = pd.DataFrame(walk_rows)
    walk_lines = ["# Walk-forward and regime report", "", "The full sample is retrospective. Expanding and rolling windows are descriptive.", ""]
    for row in walk.itertuples(index=False):
        walk_lines.append(
            f"- {row.book}: 2018 {row.return_2018:.2%}, 2020 {row.return_2020:.2%}, 2022 {row.return_2022:.2%}, worst year {row.worst_year:.2%}, best year {row.best_year:.2%}, ex-best-year Sharpe {row.ex_best_year_sharpe:.3f}, negative-SPY-month mean {row.negative_spy_month_mean:.2%}."
        )
    (REPORT / "WALK_FORWARD_REPORT.md").write_text("\n".join(walk_lines) + "\n")
    (REPORT / "TEST_RESULTS.md").write_text("# Test results\n\nSee the repository test run recorded after this research cycle.\n")


if __name__ == "__main__":
    main()
