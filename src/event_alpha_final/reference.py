"""Exact historical reproduction of the frozen V9_0 research book."""

from __future__ import annotations

from math import isclose
from pathlib import Path

import pandas as pd

from src.event_alpha_v72.config import ROOT
from src.event_alpha_v72.validation import annualized_sharpe
from src.event_alpha_v81.inputs import load_research_inputs
from src.event_alpha_v9.run import attribute, build_specs, score, simulate

EXPECTED = {
    "equity_entries": 1133,
    "etf_entries": 104,
    "entries_per_week": 1.9807692307692308,
    "net_sharpe": 1.521934531529759,
    "excess_sharpe": 1.0785284692626644,
    "session_cagr": 0.08337562792767605,
    "calendar_cagr": 0.08322650486600924,
    "max_drawdown": -0.06361412463272531,
    "annual_vol": 0.053570159150600476,
    "stress_sr": 1.3987906558336194,
    "double_sr": 1.275615296680422,
    "delay_sr": 1.5144329905549552,
    "zero_yield_sr": 1.4464395164450063,
    "fees": 22100.631542624436,
    "interest": 7707.541659454128,
}

EXTRA_EXPECTED = {
    "gross_sharpe": 1.6924852623338156,
    "calmar": 1.3106464705604821,
    "sortino": 1.9402877926592388,
    "avg_physical_cash": 0.23156109649860263,
    "avg_equity_exposure": 0.1939664115825261,
    "avg_etf_exposure": 0.5744724919188714,
    "delay2_sr": 1.4137212633922693,
    "event_expectancy": 0.022850122612889358,
    "spy_beta": 0.12132310416706535,
    "zero_week_share": 0.22552447552447552,
}

STORED_DAILY = ROOT / "outputs" / "event_v9" / "run_001" / "daily.csv"
STORED_COMPARISON = ROOT / "reports" / "event_v9" / "STRATEGY_COMPARISON.csv"


def _check(name, expected, actual, integer=False):
    tolerance = 0.01 if name in {"fees", "interest"} else 1e-7
    if integer:
        passed = actual == expected
    else:
        passed = actual is not None and isclose(float(actual), float(expected), abs_tol=tolerance, rel_tol=1e-8)
    return {"metric": name, "expected": expected, "actual": actual, "passed": bool(passed)}


def reproduce():
    inputs = load_research_inputs(date_added=False)
    spec = build_specs(inputs)["V9_0"]
    book = simulate(inputs, spec, multiplier=1.0, delay=0, cash=True, haircut=0.005)
    ledger, reconciliation = attribute(book, inputs, spec["allocation"]["equity"])

    def stress(**kwargs):
        result = simulate(inputs, spec, **kwargs)
        return annualized_sharpe(result["daily"]["net_ret"])

    stresses = {
        "stress": stress(multiplier=1.5, cash=True),
        "double": stress(multiplier=2.0, cash=True),
        "delay": stress(delay=1, cash=True),
        "delay2": stress(delay=2, cash=True),
        "zero": stress(cash=False),
        "haircut": stress(cash=True, haircut=0.015),
    }
    metrics = score("V9_0", book, inputs, ledger, stresses, inputs["quality"])
    checks = []
    for name, expected in EXPECTED.items():
        checks.append(_check(name, expected, metrics.get(name), integer=name in {"equity_entries", "etf_entries"}))
    for name, expected in EXTRA_EXPECTED.items():
        checks.append(_check(name, expected, metrics.get(name)))

    stored_daily_match = None
    if STORED_DAILY.is_file():
        stored = pd.read_csv(STORED_DAILY, parse_dates=["date"]).set_index("date")["V9_0"]
        aligned = book["daily"]["net_ret"].reindex(stored.index)
        stored_daily_match = bool(aligned.notna().all() and ((aligned - stored).abs() <= 1e-10).all())
        checks.append(
            {
                "metric": "stored_daily_returns",
                "expected": True,
                "actual": stored_daily_match,
                "passed": stored_daily_match,
            }
        )

    status = "PASS" if all(row["passed"] for row in checks) and reconciliation.get("reconciled") else "RECONCILIATION_FAILED"
    return {
        "status": status,
        "metrics": metrics,
        "checks": pd.DataFrame(checks),
        "book": book,
        "ledger": ledger,
        "reconciliation": reconciliation,
        "inputs": inputs,
        "spec": spec,
        "stored_daily_match": stored_daily_match,
        "ending_nav": float(book["ending_nav"]),
        "gate_verdict": metrics.get("gate_verdict"),
    }


def write_reproduction_report(result: dict, path: Path | None = None) -> Path:
    path = path or (ROOT / "reports" / "event_alpha_final" / "HISTORICAL_REPRODUCTION.md")
    checks = result["checks"]
    lines = [
        "# Historical reproduction of V9_0",
        "",
        f"Status: **{result['status']}**",
        "",
        "These figures are retrospective survivor-universe research results. They are not forward paper performance.",
        "",
        "The original V9 historical gate verdict remains **FAIL**.",
        "",
        "| Metric | Expected | Reproduced | Pass |",
        "|---|---:|---:|---|",
    ]
    for row in checks.itertuples(index=False):
        lines.append(f"| {row.metric} | {row.expected} | {row.actual} | {row.passed} |")
    recon = result["reconciliation"]
    lines += [
        "",
        f"Ending NAV: {result['ending_nav']:.6f}",
        f"Book reconciled: {recon.get('reconciled')}",
        f"Event reconciled: {recon.get('event_reconciled')}",
        f"Stored daily match: {result.get('stored_daily_match')}",
        f"Gate verdict: {result.get('gate_verdict')}",
        "",
        "Forward execution remains disabled unless this reproduction status is PASS.",
        "",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    checks.to_csv(ROOT / "outputs" / "event_alpha_final" / "reproduction_checks.csv", index=False)
    return path
