"""Run the frozen V7.1 accounting books. Writes local outputs only."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from event_v6.run import evaluate
from scripts.event_alpha.run_v5_alpha import _replay_long
from src.event_alpha.config import EventAlphaConfig
from src.event_alpha.signals import EventCandidate
from src.event_alpha.validation import deflated_sharpe_ratio
from src.event_alpha_v7.benchmark import build_v6_f, load_etf_panel, load_inputs
from src.event_alpha_v7.reversal import HOLD, RESID_LOOKBACK, VOL_LOOKBACK, Z_ENTRY, replay_hedged, residual_returns
from src.event_alpha_v7.trend import simulate_trend
from src.event_alpha_v71.allocation import (
    apply_legacy_mix_costs,
    equal_risk_allocation,
    legacy_combine,
    legacy_overlay_weights,
)
from src.event_alpha_v71.attribution import etf_episodes, trade_attribution
from src.event_alpha_v71.cash import known_rate_on_sessions, load_treasury_coupon_rates
from src.event_alpha_v71.causality import causal_event_window_mask, legacy_event_window_mask
from src.event_alpha_v71.config import EQUITY_COST_BPS, ETF_COST_BPS, ETF_UNIVERSE, ROOT
from src.event_alpha_v71.data import load_full_etf_history, verify_cache_hashes
from src.event_alpha_v71.portfolio import applied_equity_weights, simulate_combined_account
from src.event_alpha_v71.reporting import consistency_check, write_dashboard
from src.event_alpha_v71.trend import execution_schedule, simulate_legacy_weights, simulate_share_account
from src.event_alpha_v71.validation import annualized_sharpe, paired_sharpe_bootstrap, performance_gates, performance_metrics
from src.event_alpha.config import TICKER_TO_SECTOR

CFG = EventAlphaConfig()
REPORT = ROOT / "reports" / "event_v71"


def _next_out(base: Path) -> Path:
    if not base.exists():
        return base
    i = 2
    while True:
        candidate = base.parent / f"run_{i:03d}"
        if not candidate.exists():
            return candidate
        i += 1


def reversal_events(panels, blocked_events, causal: bool, resid: pd.DataFrame | None = None) -> list[EventCandidate]:
    resid = residual_returns(panels) if resid is None else resid
    calendar = panels["eligible"].index
    blocked = causal_event_window_mask(calendar, blocked_events) if causal else legacy_event_window_mask(calendar, blocked_events)
    events = []
    for ticker in resid.columns:
        series = resid[ticker]
        vol = series.shift(1).rolling(VOL_LOOKBACK, min_periods=40).std()
        window = series.rolling(RESID_LOOKBACK, min_periods=RESID_LOOKBACK).sum()
        z = window / (vol * np.sqrt(RESID_LOOKBACK))
        last = -10_000
        sector = TICKER_TO_SECTOR.get(ticker, "Unknown")
        for i, day in enumerate(calendar):
            if i - last < HOLD:
                continue
            if not bool(panels["eligible"].iloc[i][ticker]):
                continue
            if i in blocked.get(ticker, set()):
                continue
            score = z.iloc[i]
            if not np.isfinite(score) or score > Z_ENTRY:
                continue
            events.append(EventCandidate("S6_resid_reversal_5d", ticker, sector, day, HOLD, float(-score), f"resid_z={score:.2f}"))
            last = i
    return sorted(events, key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve))


def etf_target_on_eval(closes: pd.DataFrame, eval_calendar: pd.DatetimeIndex, delay_bars: int = 0) -> pd.DataFrame:
    from src.event_alpha_v71.trend import decision_targets

    targets = decision_targets(closes[ETF_UNIVERSE])
    schedule = execution_schedule(closes.index, eval_calendar, delay_bars=delay_bars)
    rows = []
    current = pd.Series(0.0, index=ETF_UNIVERSE)
    for dt in eval_calendar:
        if bool(schedule.loc[dt, "execute"]) and pd.notna(schedule.loc[dt, "decision_date"]):
            current = targets.loc[pd.Timestamp(schedule.loc[dt, "decision_date"]), ETF_UNIVERSE].astype(float)
        rows.append(current)
    return pd.DataFrame(rows, index=eval_calendar)


def book_row(name, net, equity_entries, etf_entries, weeks, expectancy, stress, double, delay, cash=None, extra=None):
    metrics = performance_metrics(net, risk_free_returns=None)
    gates = performance_gates(metrics, int(equity_entries), int(weeks), expectancy, float(stress))
    row = {
        "book": name,
        "equity_entries": int(equity_entries),
        "etf_entries": int(etf_entries),
        "weeks": int(weeks),
        "entries_per_week": float(equity_entries / weeks) if weeks else 0.0,
        "net_sharpe": metrics["net_sharpe"],
        "excess_sharpe": metrics["net_sharpe"] if cash is None else performance_metrics(net, cash)["excess_sharpe"],
        "cagr": metrics["cagr"],
        "calendar_cagr": metrics["calendar_cagr"],
        "max_drawdown": metrics["max_drawdown"],
        "annual_vol": metrics["annual_vol"],
        "calmar": metrics["calmar"],
        "sortino": metrics["sortino"],
        "stress_sr": float(stress),
        "double_sr": float(double),
        "delay_sr": float(delay),
        "recent_sr": annualized_sharpe(net.loc["2025-01-01":]),
        "expectancy_bps": None if expectancy is None or not np.isfinite(expectancy) else float(expectancy),
        **gates,
    }
    if extra:
        row.update(extra)
    return row


def weekly_zero_share(entries_by_week: pd.Series) -> dict:
    drought = cur = 0
    for value in entries_by_week:
        cur = cur + 1 if int(value) == 0 else 0
        drought = max(drought, cur)
    return {"zero_share": float((entries_by_week == 0).mean()), "drought": int(drought)}


def capm(net: pd.Series, spy: pd.Series) -> dict:
    joined = pd.concat([net.rename("y"), spy.rename("x")], axis=1).dropna()
    if len(joined) < 3 or float(joined["x"].var()) <= 0:
        return {"beta": np.nan, "alpha_ann": np.nan}
    beta = float(joined["y"].cov(joined["x"]) / joined["x"].var())
    alpha = float(joined["y"].mean() - beta * joined["x"].mean()) * 252.0
    return {"beta": beta, "alpha_ann": alpha}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "event_v71" / "run_001")
    args = parser.parse_args()
    out = args.out if not args.out.exists() else _next_out(args.out)
    out.mkdir(parents=True, exist_ok=False)
    REPORT.mkdir(parents=True, exist_ok=True)

    hashes = verify_cache_hashes()
    bundle = load_inputs()
    panels = bundle["panels"]
    calendar = panels["open"].index
    weeks = 572
    print("V71_0 reproduce", flush=True)
    corr = build_v6_f(bundle, corrected=True)
    m0, lots0, weeks0, daily0 = evaluate(panels, corr["events"])
    v70 = {
        "lots": m0["lots"],
        "weeks": m0["weeks"],
        "rate": m0["rate"],
        "sharpe": m0["net_sr"],
        "cagr": m0["cagr"],
        "max_dd": m0["max_dd"],
        "stress": m0["stress_sr"],
    }
    exact = (
        m0["lots"] == 1133
        and m0["weeks"] == 572
        and abs(m0["rate"] - 1.9807692307692308) <= 1e-12
        and abs(m0["net_sr"] - 1.0775172699535986) <= 1e-9
        and abs(m0["cagr"] - 0.0974323124861844) <= 1e-9
        and abs(m0["max_dd"] - (-0.1306383639046271)) <= 1e-9
        and abs(m0["stress_sr"] - 0.958546328258988) <= 1e-9
    )
    print("V7_0 exact", exact, v70, flush=True)

    print("legacy ETF and overlay", flush=True)
    legacy_etf = load_etf_panel(calendar)
    trend = simulate_trend(legacy_etf["open"], legacy_etf["close"])
    daily_c = trend["daily"]["net_ret"]
    uncosted = legacy_combine(daily0, daily_c)
    weights = legacy_overlay_weights(daily0, daily_c)
    costed = apply_legacy_mix_costs(uncosted, weights)
    saved_path = ROOT / "outputs/event_v7/run_001/V7_D_costed_daily.csv"
    overlay_status = "UNREPRODUCED"
    overlay_max_abs = None
    if saved_path.is_file():
        saved = pd.read_csv(saved_path, index_col=0, parse_dates=True).iloc[:, 0].reindex(calendar)
        overlay_max_abs = float((costed - saved).abs().max())
        if overlay_max_abs <= 1e-10:
            overlay_status = "REPRODUCED"
        elif overlay_max_abs <= 5e-6:
            overlay_status = "REPRODUCED_WITHIN_PUBLISHED_TOLERANCE"
    published = performance_metrics(costed)
    published_match = (
        abs(published["net_sharpe"] - 1.313909) <= 5e-6
        and abs(published["cagr"] - 0.071038) <= 5e-6
        and abs(published["max_drawdown"] - (-0.065883)) <= 5e-6
    )
    print("overlay", overlay_status, overlay_max_abs, published["net_sharpe"], published_match, flush=True)

    opens_full, closes_full = load_full_etf_history()
    print("warmup and share ETF", flush=True)
    warm = simulate_legacy_weights(opens_full, closes_full, calendar, warmup=True)
    legacy_local = simulate_legacy_weights(opens_full, closes_full, calendar, warmup=False)
    share = simulate_share_account(opens_full, closes_full, calendar)
    warm_15 = simulate_legacy_weights(opens_full, closes_full, calendar, warmup=True, cost_multiplier=1.5)
    share_15 = simulate_share_account(opens_full, closes_full, calendar, cost_multiplier=1.5)
    share_2 = simulate_share_account(opens_full, closes_full, calendar, cost_multiplier=2.0)
    share_d = simulate_share_account(opens_full, closes_full, calendar, delay_bars=1)

    print("equity replay for holdings", flush=True)
    eq_bundle = _replay_long(corr["events"], panels, CFG, 0.08)
    eq_weights = applied_equity_weights(eq_bundle, panels["open"])
    # Keep only names that ever receive weight. Sector ETFs and SPY stay at zero in the long book.
    used = [c for c in eq_weights.columns if float(eq_weights[c].abs().sum()) > 0]
    eq_weights = eq_weights[used]
    etf_targets = etf_target_on_eval(closes_full, calendar)

    combined_opens = panels["open"][used].copy()
    for ticker in ETF_UNIVERSE:
        combined_opens[ticker] = opens_full[ticker].reindex(calendar)
    held = eq_weights.gt(1e-12)
    if (held & combined_opens[used].isna()).any().any():
        raise ValueError("A funded equity name is missing an execution open")
    if combined_opens[ETF_UNIVERSE].isna().any().any():
        raise ValueError("Defensive ETF opens are missing on the evaluation calendar")

    cost_map = {ticker: EQUITY_COST_BPS for ticker in used}
    cost_map.update({ticker: ETF_COST_BPS for ticker in ETF_UNIVERSE})

    print("V71_4 full accounting", flush=True)
    alloc_w, forecast, scale = equal_risk_allocation(daily0, share["daily"]["net_ret"], extra_lag=1)
    legacy_timing_w, _, _ = equal_risk_allocation(daily0, share["daily"]["net_ret"], extra_lag=0)
    full = simulate_combined_account(combined_opens, eq_weights, etf_targets, alloc_w, cost_map)
    full_15 = simulate_combined_account(
        combined_opens, eq_weights, etf_targets, alloc_w, {k: v * 1.5 for k, v in cost_map.items()}
    )
    full_2 = simulate_combined_account(
        combined_opens, eq_weights, etf_targets, alloc_w, {k: v * 2.0 for k, v in cost_map.items()}
    )
    full_d = simulate_combined_account(combined_opens, eq_weights, etf_targets, alloc_w, cost_map, delay_bars=1)
    full_d2 = simulate_combined_account(combined_opens, eq_weights, etf_targets, alloc_w, cost_map, delay_bars=2)

    cash_status = "OK"
    cash_book = None
    try:
        rates = load_treasury_coupon_rates()
        known = known_rate_on_sessions(rates, calendar)
        cash_book = simulate_combined_account(combined_opens, eq_weights, etf_targets, alloc_w, cost_map, cash_rate=known)
        rf = pd.Series(
            [
                max(float(known.loc[dt]) , 0.0)
                * int(((calendar[i + 1] - dt).days if i < len(calendar) - 1 else 1))
                / 360.0
                for i, dt in enumerate(calendar)
            ],
            index=calendar,
        )
    except Exception as exc:
        cash_status = f"DATA_BLOCKED: {exc}"
        known = None
        rf = None

    print("single risk layer", flush=True)
    eq_free = _replay_long(corr["events"], panels, CFG, None)
    eq_free_w = applied_equity_weights(eq_free, panels["open"])[used]
    eq_free_ret = eq_free["replay"]["daily"]["net_ret"]
    alloc6, forecast6, scale6 = equal_risk_allocation(eq_free_ret, share["daily"]["net_ret"], extra_lag=1)
    single = simulate_combined_account(combined_opens, eq_free_w, etf_targets, alloc6, cost_map)
    single_15 = simulate_combined_account(
        combined_opens, eq_free_w, etf_targets, alloc6, {k: v * 1.5 for k, v in cost_map.items()}
    )
    single_2 = simulate_combined_account(
        combined_opens, eq_free_w, etf_targets, alloc6, {k: v * 2.0 for k, v in cost_map.items()}
    )
    single_d = simulate_combined_account(combined_opens, eq_free_w, etf_targets, alloc6, cost_map, delay_bars=1)

    print("causal reversal residuals", flush=True)
    resid = residual_returns(panels)
    blocked_events = corr["s1"] + corr["s2"]
    legacy_rev = reversal_events(panels, blocked_events, causal=False, resid=resid)
    causal_rev = reversal_events(panels, blocked_events, causal=True, resid=resid)
    rev = replay_hedged(causal_rev, panels, CFG)
    rev_15 = replay_hedged(causal_rev, panels, CFG, cost_multiplier=1.5)
    rev_2 = replay_hedged(causal_rev, panels, CFG, cost_multiplier=2.0)
    rev_d = replay_hedged(causal_rev, panels, CFG, delay_bars=1)
    legacy_rev_book = replay_hedged(legacy_rev, panels, CFG)
    causal_daily = rev["daily"]["net_ret"]
    # V71_8: causal allocation of already-net sleeves, mix costs charged once.
    alloc8, _, _ = equal_risk_allocation(daily0, causal_daily, extra_lag=1)
    raw8 = alloc8["equity"] * daily0 + alloc8["defensive"] * causal_daily
    combo8 = apply_legacy_mix_costs(raw8, alloc8, equity_bps=15.0, defensive_bps=5.0)
    raw8_15 = alloc8["equity"] * _replay_long(corr["events"], panels, CFG, 0.08, cost_multiplier=1.5)["replay"]["daily"]["net_ret"] + alloc8["defensive"] * rev_15["daily"]["net_ret"]
    combo8_15 = apply_legacy_mix_costs(raw8_15, alloc8, equity_bps=22.5, defensive_bps=7.5)

    spy = (panels["open"]["SPY"].shift(-1) / panels["open"]["SPY"] - 1.0).reindex(calendar).fillna(0.0)

    books_net = {
        "V71_0_LEGACY": daily0,
        "V71_1_LEGACY_COMBINATION": costed,
        "V71_2_WARMUP_ONLY": warm["daily"]["net_ret"],
        "V71_3_ETF_ACCOUNTING": share["daily"]["net_ret"],
        "V71_4_FULL_ACCOUNTING": full["daily"]["net_ret"],
        "V71_6_SINGLE_RISK_LAYER": single["daily"]["net_ret"],
        "V71_7_CAUSAL_REVERSAL": causal_daily,
        "V71_8_CAUSAL_REVERSAL_COMBINATION": combo8,
    }
    if cash_book is not None:
        books_net["V71_5_CASH_YIELD"] = cash_book["daily"]["net_ret"]

    stress_map = {
        "V71_0_LEGACY": (m0["stress_sr"], m0["double_sr"], m0["delay_sr"]),
        "V71_1_LEGACY_COMBINATION": (
            annualized_sharpe(apply_legacy_mix_costs(legacy_combine(
                _replay_long(corr["events"], panels, CFG, 0.08, cost_multiplier=1.5)["replay"]["daily"]["net_ret"],
                simulate_trend(legacy_etf["open"], legacy_etf["close"], cost_multiplier=1.5)["daily"]["net_ret"],
            ), legacy_overlay_weights(
                _replay_long(corr["events"], panels, CFG, 0.08, cost_multiplier=1.5)["replay"]["daily"]["net_ret"],
                simulate_trend(legacy_etf["open"], legacy_etf["close"], cost_multiplier=1.5)["daily"]["net_ret"],
            ), equity_bps=22.5, defensive_bps=7.5)),
            annualized_sharpe(apply_legacy_mix_costs(legacy_combine(
                _replay_long(corr["events"], panels, CFG, 0.08, cost_multiplier=2.0)["replay"]["daily"]["net_ret"],
                simulate_trend(legacy_etf["open"], legacy_etf["close"], cost_multiplier=2.0)["daily"]["net_ret"],
            ), legacy_overlay_weights(
                _replay_long(corr["events"], panels, CFG, 0.08, cost_multiplier=2.0)["replay"]["daily"]["net_ret"],
                simulate_trend(legacy_etf["open"], legacy_etf["close"], cost_multiplier=2.0)["daily"]["net_ret"],
            ), equity_bps=30.0, defensive_bps=10.0)),
            annualized_sharpe(apply_legacy_mix_costs(
                legacy_combine(
                    _replay_long(corr["events"], panels, CFG, 0.08, delay_bars=1)["replay"]["daily"]["net_ret"],
                    simulate_trend(legacy_etf["open"], legacy_etf["close"], delay_bars=1)["daily"]["net_ret"],
                ),
                legacy_overlay_weights(
                    _replay_long(corr["events"], panels, CFG, 0.08, delay_bars=1)["replay"]["daily"]["net_ret"],
                    simulate_trend(legacy_etf["open"], legacy_etf["close"], delay_bars=1)["daily"]["net_ret"],
                ),
            )),
        ),
        "V71_2_WARMUP_ONLY": (
            annualized_sharpe(warm_15["daily"]["net_ret"]),
            annualized_sharpe(simulate_legacy_weights(opens_full, closes_full, calendar, True, 2.0)["daily"]["net_ret"]),
            annualized_sharpe(simulate_legacy_weights(opens_full, closes_full, calendar, True, 1.0, 1)["daily"]["net_ret"]),
        ),
        "V71_3_ETF_ACCOUNTING": (
            annualized_sharpe(share_15["daily"]["net_ret"]),
            annualized_sharpe(share_2["daily"]["net_ret"]),
            annualized_sharpe(share_d["daily"]["net_ret"]),
        ),
        "V71_4_FULL_ACCOUNTING": (
            annualized_sharpe(full_15["daily"]["net_ret"]),
            annualized_sharpe(full_2["daily"]["net_ret"]),
            annualized_sharpe(full_d["daily"]["net_ret"]),
        ),
        "V71_6_SINGLE_RISK_LAYER": (
            annualized_sharpe(single_15["daily"]["net_ret"]),
            annualized_sharpe(single_2["daily"]["net_ret"]),
            annualized_sharpe(single_d["daily"]["net_ret"]),
        ),
        "V71_7_CAUSAL_REVERSAL": (
            annualized_sharpe(rev_15["daily"]["net_ret"]),
            annualized_sharpe(rev_2["daily"]["net_ret"]),
            annualized_sharpe(rev_d["daily"]["net_ret"]),
        ),
        "V71_8_CAUSAL_REVERSAL_COMBINATION": (
            annualized_sharpe(combo8_15),
            np.nan,
            np.nan,
        ),
    }
    if cash_book is not None:
        cash_15 = simulate_combined_account(
            combined_opens, eq_weights, etf_targets, alloc_w, {k: v * 1.5 for k, v in cost_map.items()}, cash_rate=known
        )
        cash_2 = simulate_combined_account(
            combined_opens, eq_weights, etf_targets, alloc_w, {k: v * 2.0 for k, v in cost_map.items()}, cash_rate=known
        )
        cash_d = simulate_combined_account(
            combined_opens, eq_weights, etf_targets, alloc_w, cost_map, cash_rate=known, delay_bars=1
        )
        stress_map["V71_5_CASH_YIELD"] = (
            annualized_sharpe(cash_15["daily"]["net_ret"]),
            annualized_sharpe(cash_2["daily"]["net_ret"]),
            annualized_sharpe(cash_d["daily"]["net_ret"]),
        )

    expectancy = {
        "V71_0_LEGACY": float(m0["expectancy_bps"]),
        "V71_1_LEGACY_COMBINATION": None,
        "V71_2_WARMUP_ONLY": None,
        "V71_3_ETF_ACCOUNTING": None,
        "V71_4_FULL_ACCOUNTING": None,
        "V71_5_CASH_YIELD": None,
        "V71_6_SINGLE_RISK_LAYER": None,
        "V71_7_CAUSAL_REVERSAL": float(rev["sim"]["trades"]["net_ret"].mean() * 10000) if len(rev["sim"]["trades"]) else None,
        "V71_8_CAUSAL_REVERSAL_COMBINATION": None,
    }
    # ETF episode expectancy from share trades, reported separately. Combined books do not inherit equity expectancy
    # as a portfolio expectancy. Equity-event expectancy remains the equity sleeve definition.
    etf_ledger = etf_episodes(share["trades"])
    entries = {
        "V71_0_LEGACY": (1133, 0),
        "V71_1_LEGACY_COMBINATION": (1133, int(trend["new_entries"])),
        "V71_2_WARMUP_ONLY": (0, int(warm["new_entries"])),
        "V71_3_ETF_ACCOUNTING": (0, int(share["new_entries"])),
        "V71_4_FULL_ACCOUNTING": (1133, int(share["new_entries"])),
        "V71_5_CASH_YIELD": (1133, int(share["new_entries"])),
        "V71_6_SINGLE_RISK_LAYER": (1133, int(share["new_entries"])),
        "V71_7_CAUSAL_REVERSAL": (int(len(rev["sim"]["trades"])), 0),
        "V71_8_CAUSAL_REVERSAL_COMBINATION": (1133, 0),
    }

    rows = []
    for name, net in books_net.items():
        eq_n, etf_n = entries[name]
        st, db, dl = stress_map[name]
        cash_rf = rf if name == "V71_5_CASH_YIELD" else None
        row = book_row(name, net, eq_n, etf_n, weeks, expectancy.get(name), st, db, dl, cash=cash_rf)
        cm = capm(net, spy)
        row["spy_beta"] = cm["beta"]
        row["spy_alpha"] = cm["alpha_ann"]
        rows.append(row)

    comparison = pd.DataFrame(rows)
    # Fill cash diagnostics from available daily frames.
    cash_lookup = {
        "V71_3_ETF_ACCOUNTING": share["daily"]["cash_weight"].mean() if "cash_weight" in share["daily"] else np.nan,
        "V71_4_FULL_ACCOUNTING": float(full["daily"]["cash_weight"].mean()),
        "V71_6_SINGLE_RISK_LAYER": float(single["daily"]["cash_weight"].mean()),
    }
    if cash_book is not None:
        cash_lookup["V71_5_CASH_YIELD"] = float(cash_book["daily"]["cash_weight"].mean())
    comparison["avg_cash"] = comparison["book"].map(lambda b: cash_lookup.get(b, np.nan))
    comparison["gates_passed"] = comparison["all_minimum"]

    daily = pd.DataFrame(books_net)
    daily.to_csv(out / "daily.csv")
    comparison.to_csv(out / "comparison.csv", index=False)
    comparison.to_csv(REPORT / "STRATEGY_COMPARISON.csv", index=False)
    full["daily"].to_csv(out / "V71_4_capital.csv")
    full["trades"].to_csv(out / "V71_4_trades.csv", index=False)
    share["trades"].to_csv(out / "V71_3_trades.csv", index=False)
    lots0.to_csv(out / "V71_0_lots.csv", index=False)

    annual = []
    monthly = []
    for name, net in books_net.items():
        for year, part in net.groupby(net.index.year):
            annual.append({"book": name, "year": int(year), "return": float((1 + part).prod() - 1), "sharpe": annualized_sharpe(part)})
        month = (1 + net).groupby(net.index.to_period("M")).prod() - 1
        for period, value in month.items():
            monthly.append({"book": name, "month": str(period), "return": float(value)})
    pd.DataFrame(annual).to_csv(REPORT / "ANNUAL_RETURNS.csv", index=False)
    pd.DataFrame(monthly).to_csv(REPORT / "MONTHLY_RETURNS.csv", index=False)
    daily.corr().to_csv(REPORT / "CORRELATION_MATRIX.csv")

    capital = full["daily"][["equity_exposure", "etf_exposure", "gross_exposure", "cash_weight", "equity_weight", "etf_weight", "active_equity", "active_etf", "cost_ret", "cum_cost"]].copy()
    capital["forecast_vol"] = forecast
    capital["scale"] = scale
    capital.to_csv(REPORT / "CAPITAL_EFFICIENCY.csv")

    sleeve = pd.DataFrame(
        [
            {"sleeve": "equity_V71_0", "net_pnl_proxy": float((1 + daily0).prod() - 1), "expectancy_bps": float(m0["expectancy_bps"])},
            {"sleeve": "etf_share", "net_pnl_proxy": float((1 + share["daily"]["net_ret"]).prod() - 1), "expectancy_bps": None},
            {"sleeve": "combined_V71_4", "fees": float(full["fees"]), "interest": float(full["interest"])},
        ]
    )
    sleeve.to_csv(REPORT / "SLEEVE_ATTRIBUTION.csv", index=False)

    print("bootstrap", flush=True)
    boot_rows = []
    for name, net in books_net.items():
        if name == "V71_0_LEGACY":
            continue
        for block in (20, 60):
            result = paired_sharpe_bootstrap(net, daily0, block_length=block, draws=5000, seed=42)
            boot_rows.append({"book": name, "block": block, **result})
    bootstrap = pd.DataFrame(boot_rows)
    bootstrap.to_csv(out / "bootstrap.csv", index=False)

    recon = {
        "v7_0_exact": exact,
        "v7_0": v70,
        "overlay_status": overlay_status,
        "overlay_max_abs": overlay_max_abs,
        "published_match": published_match,
        "uncosted_v7_d_sharpe": annualized_sharpe(uncosted),
        "reconstructed_costed_sharpe": published["net_sharpe"],
        "reconstructed_costed_cagr": published["cagr"],
        "reconstructed_costed_dd": published["max_drawdown"],
        "legacy_local_c_sharpe": annualized_sharpe(legacy_local["daily"]["net_ret"]),
        "published_c_sharpe": annualized_sharpe(daily_c),
        "warmup_sharpe": annualized_sharpe(warm["daily"]["net_ret"]),
        "share_sharpe": annualized_sharpe(share["daily"]["net_ret"]),
        "legacy_reversal_candidates": len(legacy_rev),
        "causal_reversal_candidates": len(causal_rev),
        "legacy_reversal_trades": int(len(legacy_rev_book["sim"]["trades"])),
        "causal_reversal_trades": int(len(rev["sim"]["trades"])),
        "cash_status": cash_status,
        "cash_source": "US Treasury daily 13-week coupon equivalent; FRED DTB3 download failed",
        "allocation_weight_mae_extra_lag": float((alloc_w - legacy_timing_w).abs().mean().mean()),
        "v71_4_fees": float(full["fees"]),
        "hashes": hashes,
        "dsr_v71_4_n7": deflated_sharpe_ratio(books_net["V71_4_FULL_ACCOUNTING"], n_trials=7)["dsr"],
        "dsr_v71_4_n20": deflated_sharpe_ratio(books_net["V71_4_FULL_ACCOUNTING"], n_trials=20)["dsr"],
        "dsr_v71_4_n50": deflated_sharpe_ratio(books_net["V71_4_FULL_ACCOUNTING"], n_trials=50)["dsr"],
        "delay2_v71_4": annualized_sharpe(full_d2["daily"]["net_ret"]),
        "etf_episode_count": int(len(etf_ledger)),
    }
    (out / "reconciliation.json").write_text(json.dumps(recon, indent=2, default=float))
    write_dashboard(REPORT / "dashboard.html", daily, comparison, capital, bootstrap)
    consistency_check(comparison, daily)
    print(comparison[["book", "net_sharpe", "cagr", "max_drawdown", "entries_per_week", "stress_sr", "all_minimum"]].to_string(index=False))
    print("wrote", out)


if __name__ == "__main__":
    main()
