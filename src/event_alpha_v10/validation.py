"""Baseline reconciliation, frozen gate evaluation, and independent stress runners."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha_v72.frequency import funded_equity_frequency
from src.event_alpha_v72.validation import annualized_sharpe, evaluate_frozen_gates, performance_metrics
from src.event_alpha_v9.run import build_specs as build_v9_specs
from src.event_alpha_v9.run import simulate as simulate_v9
from src.event_alpha_v10.attribution import count_funded_equity_events, reconcile_v10_book
from src.event_alpha_v10.config import V10Config
from src.event_alpha_v10.statistics import extended_return_metrics


def reconcile_v9_baselines(v9_inputs: dict, v9_csv_path) -> tuple[pd.DataFrame, bool]:
    """Reproduce V9_0, V9_1, V9_2 directly from read-only V9 code and compare to committed V9 CSV."""
    committed = pd.read_csv(v9_csv_path).set_index("book")
    specs = build_v9_specs(v9_inputs)
    rows = []
    all_ok = True
    for name in ("V9_0", "V9_1", "V9_2"):
        book = simulate_v9(v9_inputs, specs[name], cash=True)
        net = book["daily"]["net_ret"]
        m = performance_metrics(net, v9_inputs["risk_free"])
        c = committed.loc[name]
        sr_diff = abs(float(m["net_sharpe"]) - float(c["net_sharpe"]))
        cagr_diff = abs(float(m["session_cagr"]) - float(c["session_cagr"]))
        dd_diff = abs(float(m["max_drawdown"]) - float(c["max_drawdown"]))
        ex_diff = abs(float(m["excess_sharpe"]) - float(c["excess_sharpe"]))
        ok = sr_diff <= 1e-5 and cagr_diff <= 1e-5 and dd_diff <= 1e-5 and ex_diff <= 1e-5
        if not ok:
            all_ok = False
        rows.append(
            {
                "book": name,
                "expected_sharpe": float(c["net_sharpe"]),
                "actual_sharpe": float(m["net_sharpe"]),
                "sharpe_diff": sr_diff,
                "expected_excess_sr": float(c["excess_sharpe"]),
                "actual_excess_sr": float(m["excess_sharpe"]),
                "expected_cagr": float(c["session_cagr"]),
                "actual_cagr": float(m["session_cagr"]),
                "cagr_diff": cagr_diff,
                "expected_max_dd": float(c["max_drawdown"]),
                "actual_max_dd": float(m["max_drawdown"]),
                "dd_diff": dd_diff,
                "expected_entries": int(c["equity_entries"]),
                "calendar_weeks": int(len(pd.period_range(net.index.min(), net.index.max(), freq="W-SUN"))),
                "ending_nav": float(book["ending_nav"]),
                "fees": float(book["fees"]),
                "interest": float(book["interest"]),
                "avg_physical_cash": float(book["daily"]["cash_weight"].iloc[:-1].mean()),
                "reconciled": ok,
            }
        )
    return pd.DataFrame(rows), all_ok


def score_v10_book(
    book_id: str,
    entry: dict,
    v9_inputs: dict,
    stresses: dict[str, float],
    cfg: V10Config,
    quality: str,
    v9_ref_row: dict | None = None,
) -> dict:
    """Compute canonical metrics, reconciliation, and frozen gates for one V10 book."""
    book = entry["book"]
    daily = book["daily"]
    net = daily["net_ret"]
    calendar = net.index
    metrics = performance_metrics(net, v9_inputs["risk_free"])
    ext = extended_return_metrics(net, v9_inputs["risk_free"], v9_inputs["spy"])

    if v9_ref_row is not None:
        funded_entries = int(v9_ref_row["equity_entries"])
        n_weeks = int(len(pd.period_range(calendar.min(), calendar.max(), freq="W-SUN")))
        epw = float(v9_ref_row["entries_per_week"])
        zero_wk = float(v9_ref_row["zero_week_share"])
        expectancy = float(v9_ref_row["event_expectancy"])
        longest_drought = int(v9_ref_row.get("longest_drought", 0))
    else:
        ev_ledger = count_funded_equity_events(
            entry["eq_weights"],
            entry["base_plans"],
            entry["fund_plans"],
            calendar,
        )
        freq = funded_equity_frequency(ev_ledger, calendar)
        funded_entries = int(freq["funded_entries"])
        n_weeks = int(freq["weeks"])
        epw = float(freq["entries_per_week"])
        zero_wk = float(freq["zero_week_share"])
        longest_drought = int(freq["longest_drought"])
        # Approximate funded expectancy from net return of active days if standalone,
        # or from event-level forward open-to-open minus 30 bps RT on funded events.
        expectancy = _approx_event_expectancy(ev_ledger, v9_inputs["panels"]["open"], cfg.equity_cost_bps * 2.0 / 10_000.0)

    trades = book["trades"]
    etf_names = set(v9_inputs["etf_names"])
    etf_entries = 0
    if trades is not None and not trades.empty:
        etf_entries = int(
            ((trades["new_entry"]) & (trades["ticker"].isin(etf_names)) & (trades["reason"] != "terminal_liquidation")).sum()
        )

    recon = reconcile_v10_book(
        book,
        list(entry["eq_weights"].columns),
        list(entry["etf_targets"].columns),
        combined_opens_safe(v9_inputs, list(entry["eq_weights"].columns), list(entry["etf_targets"].columns)),
    )

    gates, verdict = evaluate_frozen_gates(
        {
            "net_sharpe": metrics["net_sharpe"],
            "session_cagr": metrics["session_cagr"],
            "entries_per_week": epw,
            "max_drawdown": metrics["max_drawdown"],
            "event_expectancy": expectancy,
            "stress_sharpe": stresses.get("stress", np.nan),
            "funded_entries": funded_entries,
            "weeks": n_weeks,
        }
    )
    strict_pass = bool(verdict == "PASS" and gates.get("frequency_band") == "PASS")
    min_pass = bool(verdict == "PASS")

    return {
        "book": book_id,
        "label": entry["spec"]["label"],
        "benchmark": entry["spec"]["benchmark"],
        "data_quality": quality,
        "is_empty": bool(entry.get("is_empty", False)),
        "funded_equity_events": funded_entries,
        "etf_episodes": etf_entries,
        "calendar_weeks": n_weeks,
        "entries_per_week": epw,
        "zero_week_share": zero_wk,
        "longest_drought": longest_drought,
        "net_sharpe": metrics["net_sharpe"],
        "excess_sharpe": metrics["excess_sharpe"],
        "gross_sharpe": annualized_sharpe(net + daily["cost_ret"] - daily["interest_ret"]),
        "session_cagr": metrics["session_cagr"],
        "calendar_cagr": metrics["calendar_cagr"],
        "max_drawdown": metrics["max_drawdown"],
        "annual_vol": metrics["annual_vol"],
        "calmar": metrics["calmar"],
        "sortino": metrics["sortino"],
        "avg_physical_cash": float(daily["cash_weight"].iloc[:-1].mean()),
        "avg_equity_exposure": float(daily["equity_exposure"].iloc[:-1].mean()),
        "avg_etf_exposure": float(daily["defensive_exposure"].iloc[:-1].mean()),
        "avg_capital_utilization": float(daily["gross_exposure"].iloc[:-1].mean()),
        "stress_1_5x_sr": stresses.get("stress", np.nan),
        "stress_2_0x_sr": stresses.get("double", np.nan),
        "delay_1d_sr": stresses.get("delay1", np.nan),
        "delay_2d_sr": stresses.get("delay2", np.nan),
        "zero_yield_sr": stresses.get("zero_yield", np.nan),
        "extra_haircut_sr": stresses.get("haircut", np.nan),
        "event_expectancy": expectancy,
        "fees": float(book["fees"]),
        "interest": float(book["interest"]),
        "interest_share_of_pnl": float(book["interest"] / (book["ending_nav"] - 100_000.0)) if abs(book["ending_nav"] - 100_000.0) > 1.0 else np.nan,
        "ending_nav": float(book["ending_nav"]),
        "nav_recon_gap": float(recon["gap"]),
        "nav_reconciled": bool(recon["reconciled"]),
        "equity_net_pnl": float(recon["equity_net"]),
        "etf_net_pnl": float(recon["etf_net"]),
        "strict_pass": strict_pass,
        "minimum_frequency_pass": min_pass,
        "gate_verdict": "INCOMPLETE" if expectancy is None else verdict,
        **{f"gate_{k}": v for k, v in gates.items()},
        **ext,
    }


def combined_opens_safe(v9_inputs: dict, eq_cols: list[str], etf_cols: list[str]) -> pd.DataFrame:
    cal = v9_inputs["calendar"]
    frame = v9_inputs["panels"]["open"][eq_cols].copy() if eq_cols else pd.DataFrame(index=cal)
    for t in etf_cols:
        frame[t] = v9_inputs["opens_full"][t].reindex(cal)
    return frame


def _approx_event_expectancy(ev_ledger: pd.DataFrame, opens: pd.DataFrame, cost_rt: float) -> float | None:
    if ev_ledger is None or ev_ledger.empty:
        return None
    rets = []
    for row in ev_ledger.itertuples(index=False):
        tk = str(row.ticker)
        if tk not in opens.columns:
            continue
        o0 = float(opens.at[pd.Timestamp(row.execution_date), tk])
        o1 = float(opens.at[pd.Timestamp(row.exit_date), tk])
        if np.isfinite(o0) and o0 > 0 and np.isfinite(o1) and o1 > 0:
            rets.append(o1 / o0 - 1.0 - cost_rt)
    return float(np.mean(rets)) if rets else None
