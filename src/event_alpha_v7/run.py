"""Run the frozen V7 books. Writes local outputs only."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from event_v6.run import drawdown, evaluate, v
from src.event_alpha.config import EventAlphaConfig
from src.event_alpha.frequency import compute_weekly_distribution
from src.event_alpha.signals import generate_industry_dislocation_events
from src.event_alpha.validation import deflated_sharpe_ratio
from src.event_alpha_v7.allocate import combine_equal_risk, prioritize_s4, sleeve_risk_budget_returns
from src.event_alpha_v7.benchmark import build_v6_f, load_etf_panel, load_inputs, sha256
from src.event_alpha_v7.reversal import generate_reversal_events, replay_hedged
from src.event_alpha_v7.trend import simulate_trend
from scripts.event_alpha.run_v5_alpha import _cagr, _sharpe

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs" / "event_v7" / "run_001"
CFG = EventAlphaConfig()


def paired(a: pd.Series, b: pd.Series, block: int, draws: int = 5000, seed: int = 42) -> tuple[float, float]:
    both = pd.concat([a, b], axis=1).dropna().to_numpy()
    n = len(both)
    rng = np.random.default_rng(seed)
    diffs = []
    n_blocks = (n + block - 1) // block
    for _ in range(draws):
        starts = rng.integers(0, n, size=n_blocks)
        idx = ((starts[:, None] + np.arange(block)) % n).ravel()[:n]
        sample = both[idx]
        diffs.append(_sharpe(sample[:, 0]) - _sharpe(sample[:, 1]))
    lo, hi = np.quantile(diffs, [0.025, 0.975])
    return float(lo), float(hi)


def weekly_stats(trades: pd.DataFrame, calendar: pd.DatetimeIndex) -> dict:
    weekly = compute_weekly_distribution(trades, calendar)
    counts = weekly["total_entries"]
    drought = cur = 0
    for value in counts:
        cur = cur + 1 if int(value) == 0 else 0
        drought = max(drought, cur)
    return {
        "weeks": int(len(counts)),
        "zero_share": float((counts == 0).mean()),
        "one_two_share": float(counts.between(1, 2).mean()),
        "drought": int(drought),
        "entries": int(counts.sum()),
    }


def rolling_sharpe(net: pd.Series, window: int) -> dict:
    roll = net.rolling(window).apply(lambda x: _sharpe(pd.Series(x)), raw=False).dropna()
    if roll.empty:
        return {"min": None, "median": None, "last": None}
    return {"min": float(roll.min()), "median": float(roll.median()), "last": float(roll.iloc[-1])}


def month_corr(book: pd.Series, spy: pd.Series) -> float | None:
    b = (1 + book).groupby(book.index.to_period("M")).prod() - 1
    s = (1 + spy).groupby(spy.index.to_period("M")).prod() - 1
    joined = pd.concat([b, s], axis=1, keys=["b", "s"]).dropna()
    neg = joined[joined["s"] < 0]
    if len(neg) < 3:
        return None
    return float(neg["b"].corr(neg["s"]))


def ex_best_year(net: pd.Series) -> dict:
    yearly = (1 + net).groupby(net.index.year).prod() - 1
    best = int(yearly.idxmax())
    trimmed = net.copy()
    trimmed.loc[trimmed.index.year == best] = 0.0
    return {"best_year": best, "best_year_ret": float(yearly.loc[best]), "ex_sr": _sharpe(trimmed), "ex_cagr": _cagr(trimmed)}


def worst_dd_window(net: pd.Series) -> dict:
    nav = (1 + net).cumprod()
    peak = nav.cummax().clip(lower=1.0)
    dd = nav / peak - 1.0
    trough = dd.idxmin()
    peak_date = nav.loc[:trough].idxmax()
    return {"peak": str(pd.Timestamp(peak_date).date()), "trough": str(pd.Timestamp(trough).date()), "dd": float(dd.min())}


def random_events(panels, n_events: int, seed: int, hold: int = 5):
    from src.event_alpha.signals import EventCandidate
    from src.event_alpha.config import TICKER_TO_SECTOR

    rng = np.random.default_rng(seed)
    elig = panels["eligible"]
    calendar = list(elig.index)
    events = []
    for _ in range(n_events):
        i = int(rng.integers(130, len(calendar) - hold - 2))
        names = [c for c in elig.columns if bool(elig.iloc[i][c])]
        if not names:
            continue
        ticker = str(rng.choice(names))
        events.append(
            EventCandidate("S6_random", ticker, TICKER_TO_SECTOR.get(ticker, "Unknown"), calendar[i], hold, 1.0, "random")
        )
    return events


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=False)
    bundle = load_inputs()
    panels = bundle["panels"]
    calendar = panels["open"].index
    base = build_v6_f(bundle, corrected=False)
    corr = build_v6_f(bundle, corrected=True)

    print("reproduce V6_F", flush=True)
    v6_metrics, v6_lots, v6_weeks, v6_daily = evaluate(panels, base["events"])
    print("V7_0", flush=True)
    m0, lots0, weeks0, daily0 = evaluate(panels, corr["events"])

    books = {}
    daily = {"V6_F": v6_daily, "V7_0": daily0}
    books["V6_F"] = {**v6_metrics, "equity_entries": v6_metrics["lots"], "etf_entries": 0}
    books["V7_0"] = {**m0, "equity_entries": m0["lots"], "etf_entries": 0}
    lots0.to_csv(OUT / "V7_0_lots.csv", index=False)

    print("V7_A", flush=True)
    sleeve_daily = {}
    sleeve_stress = {}
    for sleeve, key in [("S1", "s1"), ("S2", "s2_f"), ("S4", "s4")]:
        events = v._sort_events(corr[key])
        sm, _, _, sd = evaluate(panels, events)
        sleeve_daily[sleeve] = sd
        stress = v._replay_long(events, panels, CFG, 0.08, cost_multiplier=1.5)["replay"]["daily"]["net_ret"]
        sleeve_stress[sleeve] = stress
        print(" sleeve", sleeve, sm["lots"], round(sm["net_sr"], 4), flush=True)
    daily_a = sleeve_risk_budget_returns(sleeve_daily)
    daily["V7_A"] = daily_a
    stress_a = sleeve_risk_budget_returns(sleeve_stress)
    books["V7_A"] = {
        "lots": int(m0["lots"]),
        "equity_entries": int(m0["lots"]),
        "etf_entries": 0,
        "weeks": 572,
        "rate": float(m0["rate"]),
        "net_sr": _sharpe(daily_a),
        "cagr": _cagr(daily_a),
        "max_dd": float(drawdown(daily_a)),
        "stress_sr": _sharpe(stress_a),
        "recent_sr": _sharpe(daily_a.loc["2025-01-01":]),
        "expectancy_bps": float("nan"),
        "note": "equity entries are the standalone sleeve entries, reported separately from the combined path",
    }

    print("V7_B", flush=True)
    mb, lots_b, weeks_b, daily_b = evaluate(panels, prioritize_s4(corr["events"]))
    daily["V7_B"] = daily_b
    books["V7_B"] = {**mb, "equity_entries": mb["lots"], "etf_entries": 0}
    lots_b.to_csv(OUT / "V7_B_lots.csv", index=False)

    print("V7_C", flush=True)
    etf = load_etf_panel(calendar)
    trend = simulate_trend(etf["open"], etf["close"])
    trend_15 = simulate_trend(etf["open"], etf["close"], cost_multiplier=1.5)
    trend_2 = simulate_trend(etf["open"], etf["close"], cost_multiplier=2.0)
    trend_d = simulate_trend(etf["open"], etf["close"], delay_bars=1)
    daily_c = trend["daily"]["net_ret"]
    daily["V7_C"] = daily_c
    books["V7_C"] = {
        "lots": int(trend["new_entries"]),
        "equity_entries": 0,
        "etf_entries": int(trend["new_entries"]),
        "rebalances": int(trend["rebalances"]),
        "weeks": 572,
        "rate": float(trend["new_entries"] / 572),
        "net_sr": _sharpe(daily_c),
        "cagr": _cagr(daily_c),
        "max_dd": float(drawdown(daily_c)),
        "stress_sr": _sharpe(trend_15["daily"]["net_ret"]),
        "double_sr": _sharpe(trend_2["daily"]["net_ret"]),
        "delay_sr": _sharpe(trend_d["daily"]["net_ret"]),
        "recent_sr": _sharpe(daily_c.loc["2025-01-01":]),
        "expectancy_bps": float(daily_c.mean() * 10000),
    }

    print("V7_E residuals", flush=True)
    blocked = corr["s1"] + corr["s2"]
    rev_events = generate_reversal_events(panels, blocked)
    print("V7_E events", len(rev_events), flush=True)
    rev = replay_hedged(rev_events, panels, CFG)
    rev_15 = replay_hedged(rev_events, panels, CFG, cost_multiplier=1.5)
    rev_2 = replay_hedged(rev_events, panels, CFG, cost_multiplier=2.0)
    rev_d = replay_hedged(rev_events, panels, CFG, delay_bars=1)
    daily_e = rev["daily"]["net_ret"]
    daily["V7_E"] = daily_e
    rev_trades = rev["sim"]["trades"]
    rev_week = weekly_stats(rev_trades, calendar) if len(rev_trades) else {"weeks": 572, "zero_share": 1, "one_two_share": 0, "drought": 572, "entries": 0}
    books["V7_E"] = {
        "lots": int(len(rev_trades)),
        "equity_entries": int(len(rev_trades)),
        "etf_entries": 0,
        "candidates": len(rev_events),
        "weeks": rev_week["weeks"],
        "rate": float(len(rev_trades) / rev_week["weeks"]),
        "net_sr": _sharpe(daily_e),
        "cagr": _cagr(daily_e),
        "max_dd": float(drawdown(daily_e)),
        "stress_sr": _sharpe(rev_15["daily"]["net_ret"]),
        "double_sr": _sharpe(rev_2["daily"]["net_ret"]),
        "delay_sr": _sharpe(rev_d["daily"]["net_ret"]),
        "recent_sr": _sharpe(daily_e.loc["2025-01-01":]),
        "expectancy_bps": float(rev_trades["net_ret"].mean() * 10000) if len(rev_trades) else float("nan"),
        "zero_share": rev_week["zero_share"],
        "drought": rev_week["drought"],
    }
    rev_trades.to_csv(OUT / "V7_E_trades.csv", index=False)

    print("V7_D and V7_F", flush=True)
    daily_d = combine_equal_risk(daily0, daily_c)
    daily_f = combine_equal_risk(daily0, daily_e)
    daily["V7_D"] = daily_d
    daily["V7_F"] = daily_f
    stress0 = v._replay_long(corr["events"], panels, CFG, 0.08, cost_multiplier=1.5)["replay"]["daily"]["net_ret"]
    books["V7_D"] = {
        "lots": int(m0["lots"]),
        "equity_entries": int(m0["lots"]),
        "etf_entries": int(trend["new_entries"]),
        "weeks": 572,
        "rate": float(m0["rate"]),
        "net_sr": _sharpe(daily_d),
        "cagr": _cagr(daily_d),
        "max_dd": float(drawdown(daily_d)),
        "stress_sr": _sharpe(combine_equal_risk(stress0, trend_15["daily"]["net_ret"])),
        "recent_sr": _sharpe(daily_d.loc["2025-01-01":]),
        "expectancy_bps": float(m0["expectancy_bps"]),
    }
    books["V7_F"] = {
        "lots": int(m0["lots"]),
        "equity_entries": int(m0["lots"] + len(rev_trades)),
        "etf_entries": 0,
        "weeks": 572,
        "rate": float(m0["rate"]),
        "v7e_entries": int(len(rev_trades)),
        "net_sr": _sharpe(daily_f),
        "cagr": _cagr(daily_f),
        "max_dd": float(drawdown(daily_f)),
        "stress_sr": _sharpe(combine_equal_risk(stress0, rev_15["daily"]["net_ret"])),
        "recent_sr": _sharpe(daily_f.loc["2025-01-01":]),
        "expectancy_bps": float(m0["expectancy_bps"]),
    }

    print("S3 control", flush=True)
    s3 = generate_industry_dislocation_events(panels)
    s3m, _, _, s3d = evaluate(panels, s3)
    daily["S3"] = s3d
    books["S3"] = {**s3m, "equity_entries": s3m["lots"], "etf_entries": 0}

    print("random controls", flush=True)
    random_rows = []
    for seed in range(20):
        rnd = replay_hedged(random_events(panels, len(rev_events), seed), panels, CFG)
        random_rows.append({"seed": seed, "net_sr": _sharpe(rnd["daily"]["net_ret"]), "cagr": _cagr(rnd["daily"]["net_ret"])})
    random_df = pd.DataFrame(random_rows)
    random_df.to_csv(OUT / "random_controls.csv", index=False)

    spy = (panels["open"]["SPY"].shift(-1) / panels["open"]["SPY"] - 1).fillna(0.0)
    rows = []
    robust = {}
    for name, series in daily.items():
        series = series.reindex(calendar).fillna(0.0)
        daily[name] = series
        ref = daily["V7_0"]
        lo20, hi20 = paired(series, ref, 20) if name != "V7_0" else (0.0, 0.0)
        lo60, hi60 = paired(series, ref, 60) if name != "V7_0" else (0.0, 0.0)
        row = {"book": name, **books[name]}
        row["delta_sr_vs_v7_0"] = row["net_sr"] - books["V7_0"]["net_sr"]
        row["ci20_low"], row["ci20_high"] = lo20, hi20
        row["ci60_low"], row["ci60_high"] = lo60, hi60
        row["dsr_n7"] = deflated_sharpe_ratio(series, n_trials=7)["dsr"]
        row["corr_v7_0"] = float(series.corr(ref))
        row["neg_month_corr_spy"] = month_corr(series, spy.reindex(series.index).fillna(0.0))
        rows.append(row)
        robust[name] = {
            "roll_12m": rolling_sharpe(series, 252),
            "roll_36m": rolling_sharpe(series, 756),
            "ex_best_year": ex_best_year(series),
            "worst_dd": worst_dd_window(series),
            "expanding": {
                str(year): _sharpe(series.loc[: f"{year}-12-31"])
                for year in range(2018, 2027)
            },
        }
        yearly = []
        for year, part in series.groupby(series.index.year):
            yearly.append({"book": name, "year": int(year), "ret": float((1 + part).prod() - 1), "sharpe": _sharpe(part)})
        pd.DataFrame(yearly).to_csv(OUT / f"{name}_yearly.csv", index=False)

    comparison = pd.DataFrame(rows)
    comparison.to_csv(OUT / "comparison.csv", index=False)
    pd.DataFrame(daily).to_csv(OUT / "daily.csv")
    corr_frame = pd.DataFrame({k: daily[k] for k in ["V7_0", "V7_A", "V7_B", "V7_C", "V7_D", "V7_E", "V7_F", "S3"]})
    corr_frame.corr().to_csv(OUT / "correlation_matrix.csv")
    (OUT / "robustness.json").write_text(json.dumps(robust, indent=2))
    provenance = {
        "inputs": {str(p): sha256(p) for p in bundle["files"]},
        "etf_cache": sha256(ROOT / "outputs" / "event_v7" / "etf_ohlcv.parquet"),
        "v6_f": {k: v6_metrics[k] for k in ["lots", "weeks", "rate", "net_sr", "cagr", "max_dd", "stress_sr"]},
        "random_median_sr": float(random_df["net_sr"].median()),
        "v7e_sr": books["V7_E"]["net_sr"],
        "v7e_beats_random_share": float((random_df["net_sr"] < books["V7_E"]["net_sr"]).mean()),
    }
    (OUT / "provenance.json").write_text(json.dumps(provenance, indent=2, default=float))
    print(comparison[["book", "net_sr", "cagr", "max_dd", "rate", "stress_sr", "corr_v7_0"]].to_string(index=False))


if __name__ == "__main__":
    main()
