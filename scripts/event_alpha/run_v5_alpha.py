"""Event Alpha V5 runner. Reads cached V5 data. Does not touch live V1 or AWS."""

from __future__ import annotations

import hashlib
import json
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.event_alpha.config import EQUITY_UNIVERSE, SECTOR_TO_ETF, TICKER_TO_SECTOR, EventAlphaConfig
from src.event_alpha.data_loader import fetch_or_load_event_ohlcv
from src.event_alpha.frequency import compute_weekly_distribution, weeks
from src.event_alpha.portfolio import simulate_overlapping_events
from src.event_alpha.risk import LotPlan, capm, precompute_beta, precompute_vol, replay_lots
from src.event_alpha.sec_form4 import load_or_build_form4_purchases
from src.event_alpha.signals import EventCandidate
from src.event_alpha.validation import deflated_sharpe_ratio
from src.event_alpha_v4 import (
    generate_s1_insider_60d,
    generate_s2_pead_gap_events,
    generate_s4_mom_pullback_events,
)
from src.event_alpha_v5.data import apply_date_added_filter, fetch_or_load_v5_ohlcv
from src.event_alpha_v5.residual import replay_sector_residual
from src.event_alpha_v5.sec import load_earnings_8k
from src.event_alpha_v5.signals import (
    generate_s1_insider_60d as generate_s1_v5,
    generate_s2_earnings_events,
    generate_s2_pead_gap_events as generate_s2_gap_v5,
    generate_s4_mom_pullback_events as generate_s4_v5,
)
from src.event_alpha_v5.universe import load_or_build_universe, ticker_sector_map

REPORT_DIR = ROOT / "reports" / "event_alpha_v5"
OUT_DIR = ROOT / "outputs" / "event_alpha_v5"
V4_CACHE = ROOT / "outputs" / "event_alpha"


def _sharpe(series: pd.Series | np.ndarray) -> float:
    arr = np.asarray(series, dtype=float)
    arr = arr[np.isfinite(arr)]
    if len(arr) < 2:
        return 0.0
    sd = float(np.std(arr, ddof=1))
    return float(np.mean(arr) / sd * np.sqrt(252.0)) if sd > 1e-12 else 0.0


def _max_dd(series: pd.Series) -> float:
    r = series.dropna().astype(float)
    if r.empty:
        return 0.0
    nav = (1.0 + r).cumprod()
    return float((nav / nav.cummax() - 1.0).min())


def _cagr(series: pd.Series) -> float:
    r = series.dropna().astype(float)
    if len(r) < 2:
        return 0.0
    nav_end = float((1.0 + r).prod())
    years = max(len(r) / 252.0, 1e-9)
    return float(nav_end ** (1.0 / years) - 1.0) if nav_end > 0.0 else -1.0


def _plans(trades: pd.DataFrame, calendar: pd.DatetimeIndex) -> list[LotPlan]:
    pos = {pd.Timestamp(d): i for i, d in enumerate(calendar)}
    out: list[LotPlan] = []
    for row in trades.itertuples(index=False):
        e_dt = pd.Timestamp(row.entry_date)
        x_dt = pd.Timestamp(row.exit_date)
        if e_dt not in pos or x_dt not in pos:
            continue
        out.append(
            LotPlan(
                trade_id=str(row.trade_id),
                sleeve=str(row.sleeve),
                ticker=str(row.ticker),
                sector=str(row.sector),
                entry_idx=pos[e_dt],
                exit_idx=pos[x_dt],
                base_weight=float(row.weight),
            )
        )
    return out


def _weekly(trades: pd.DataFrame, calendar: pd.DatetimeIndex) -> dict[str, Any]:
    dist = compute_weekly_distribution(trades, calendar)
    counts = dist["total_entries"].to_numpy(dtype=int)
    n_weeks = len(counts)
    n_entries = int(counts.sum())
    drought = cur = 0
    for v in counts:
        if v == 0:
            cur += 1
            drought = max(drought, cur)
        else:
            cur = 0
    return {
        "n_weeks": n_weeks,
        "n_entries": n_entries,
        "trades_per_week": float(n_entries / max(n_weeks, 1)),
        "freq_pass_1_5": bool(n_weeks > 0 and n_entries >= 1.5 * n_weeks),
        "freq_pass_2_0": bool(n_weeks > 0 and n_entries >= 2.0 * n_weeks),
        "zero_week_share": float((counts == 0).mean()) if n_weeks else 0.0,
        "max_zero_drought": int(drought),
    }


def _sort_events(events: list[EventCandidate]) -> list[EventCandidate]:
    return sorted(events, key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve))


def _replay_long(
    events: list[EventCandidate],
    panels: dict[str, pd.DataFrame],
    cfg: EventAlphaConfig,
    vol_target: float | None,
    cost_multiplier: float = 1.0,
    delay_bars: int = 0,
) -> dict[str, Any]:
    opens = panels["open"]
    close_ret = panels["close"].pct_change(fill_method=None)
    spy_open_ret = (opens["SPY"].shift(-1) / opens["SPY"] - 1.0).fillna(0.0)
    sector_ret = close_ret[list(SECTOR_TO_ETF.values())].rename(columns={v: k for k, v in SECTOR_TO_ETF.items()})
    sim = simulate_overlapping_events(
        events, opens, cfg, cost_multiplier=cost_multiplier, delay_bars=delay_bars
    )
    plans = _plans(sim["trades"], opens.index)
    rep = replay_lots(
        plans,
        opens,
        close_ret,
        spy_open_ret,
        sector_ret,
        mode="control",
        cfg=cfg,
        cost_multiplier=cost_multiplier,
        vol_target=vol_target,
        vol_table=precompute_vol(close_ret),
        beta_table=precompute_beta(close_ret),
    )
    return {"sim": sim, "replay": rep, "plans": plans, "spy_open_ret": spy_open_ret}


def _metrics_row(
    name: str,
    trades: pd.DataFrame,
    daily: pd.DataFrame,
    calendar: pd.DatetimeIndex,
    spy_open_ret: pd.Series,
    extra: dict[str, Any],
) -> dict[str, Any]:
    net = daily["net_ret"]
    ws = _weekly(trades, calendar)
    frozen = net.index >= pd.Timestamp("2025-01-01")
    cm = capm(net, spy_open_ret.reindex(net.index))
    exp_bps = float(trades["net_ret"].mean() * 10_000.0) if trades is not None and not trades.empty and "net_ret" in trades.columns else extra.get("expectancy_bps", np.nan)
    row = {
        "strategy": name,
        "n_trades": int(len(trades)) if trades is not None else int(ws["n_entries"]),
        "trades_per_week": round(ws["trades_per_week"], 3),
        "freq_pass_1_5": ws["freq_pass_1_5"],
        "freq_pass_2_0": ws["freq_pass_2_0"],
        "zero_week_pct": round(ws["zero_week_share"] * 100.0, 1),
        "max_zero_drought": ws["max_zero_drought"],
        "net_sharpe": round(_sharpe(net), 4),
        "frozen_25_26_sr": round(_sharpe(net.loc[frozen]), 4),
        "cagr_pct": round(_cagr(net) * 100.0, 2),
        "max_dd_pct": round(_max_dd(net) * 100.0, 2),
        "expectancy_bps": round(float(exp_bps), 2) if np.isfinite(exp_bps) else np.nan,
        "avg_gross_pct": round(float(daily["gross_exposure"].mean() * 100.0), 2),
        "spy_beta": round(float(cm["beta"]), 4) if np.isfinite(cm["beta"]) else np.nan,
        "alpha_ann_pct": round(float(cm["alpha_ann"] * 100.0), 2) if np.isfinite(cm["alpha_ann"]) else np.nan,
        "n_weeks": ws["n_weeks"],
    }
    row.update(extra)
    return row


def _gate_count(r: pd.Series) -> tuple[int, list[str]]:
    checks = {
        "freq>=1.50": bool(r["freq_pass_1_5"]),
        "sr>=1.50": bool(r["net_sharpe"] >= 1.50),
        "dd>=-12%": bool(r["max_dd_pct"] >= -12.0),
        "exp>0": bool(r["expectancy_bps"] > 0.0) if pd.notna(r["expectancy_bps"]) else False,
        "sr_1.5x>0": bool(r["sr_1_5x"] > 0.0),
    }
    return sum(checks.values()), [k for k, v in checks.items() if v]


def main() -> None:
    t0 = time.time()
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cfg = EventAlphaConfig()
    cfg_div = replace(cfg, max_position_weight=0.05, max_sector_exposure=0.20, max_concurrent_positions=20)

    panels_121, _ = fetch_or_load_event_ohlcv(cfg, cache_path=V4_CACHE / "ohlcv_2016_2026.parquet")
    purch_121_old, _ = load_or_build_form4_purchases(
        cfg, panels_121["open"].index, cache_path=V4_CACHE / "sec_form4_purchases_2016_2026.parquet"
    )

    universe, _ = load_or_build_universe(OUT_DIR / "universe_sp500.csv")
    sector_map = ticker_sector_map(universe)
    panels_u, _ = fetch_or_load_v5_ohlcv(
        universe["ticker"].astype(str).tolist(), cfg, cache_path=OUT_DIR / "ohlcv_sp500_2016_2026.parquet"
    )
    panels_u["eligible"] = apply_date_added_filter(panels_u["eligible"], universe)
    purch_u = pd.read_parquet(OUT_DIR / "sec_form4_purchases.parquet")
    earn = load_earnings_8k(panels_u["open"].index, OUT_DIR / "earnings_8k.parquet")
    earn_121 = earn[earn["ticker"].isin(panels_121["eligible"].columns)].copy() if not earn.empty else earn

    # Restrict expanded purchases to available eligible columns.
    if not purch_u.empty:
        purch_u = purch_u[purch_u["ticker"].isin(panels_u["eligible"].columns)].copy()
        purch_121_new = purch_u[purch_u["ticker"].isin(panels_121["eligible"].columns)].copy()
    else:
        purch_121_new = purch_121_old

    # Event lists
    v4_s1 = generate_s1_insider_60d(purch_121_old, panels_121["eligible"], hold_bars=60)
    v4_s2 = generate_s2_pead_gap_events(panels_121, hold_bars=20)
    v4_s4 = generate_s4_mom_pullback_events(panels_121, hold_bars=20)
    v4_tri = _sort_events(v4_s1 + v4_s2 + v4_s4)

    map_121 = {t: TICKER_TO_SECTOR[t] for t in EQUITY_UNIVERSE}
    a_s1 = generate_s1_v5(purch_121_new, panels_121["eligible"], map_121, hold_bars=60)
    a_s2 = generate_s2_earnings_events(panels_121, earn_121, map_121, hold_bars=20)
    a_s4 = generate_s4_v5(panels_121, map_121, hold_bars=20)
    a_tri = _sort_events(a_s1 + a_s2 + a_s4)

    b_s1 = generate_s1_v5(purch_u, panels_u["eligible"], sector_map, hold_bars=60)
    b_s2 = generate_s2_gap_v5(panels_u, sector_map, hold_bars=20)
    b_s4 = generate_s4_v5(panels_u, sector_map, hold_bars=20)
    b_tri = _sort_events(b_s1 + b_s2 + b_s4)

    c_s2 = generate_s2_earnings_events(panels_u, earn, sector_map, hold_bars=20)
    c_tri = _sort_events(b_s1 + c_s2 + b_s4)

    print(
        "events",
        f"V4_tri={len(v4_tri)} A={len(a_tri)} B={len(b_tri)} C={len(c_tri)}",
        f"S1_u={len(b_s1)} S2gap_u={len(b_s2)} S2earn_u={len(c_s2)} S4_u={len(b_s4)} earn_rows={len(earn)}",
        flush=True,
    )

    specs: list[tuple[str, list[EventCandidate], dict[str, pd.DataFrame], EventAlphaConfig, str]] = [
        ("V5_0_anchor_v4d", v4_tri, panels_121, cfg, "long"),
        ("V5_A_121_earn", a_tri, panels_121, cfg, "long"),
        ("V5_B_spx_gap", b_tri, panels_u, cfg, "long"),
        ("V5_C_spx_earn", c_tri, panels_u, cfg, "long"),
        ("V5_D_spx_earn_div", c_tri, panels_u, cfg_div, "long"),
        ("V5_E_121_residual", v4_tri, panels_121, cfg, "residual"),
        ("V5_F_spx_earn_div_residual", c_tri, panels_u, cfg_div, "residual"),
    ]

    rows: list[dict[str, Any]] = []
    curves: dict[str, pd.Series] = {}
    ledgers: dict[str, pd.DataFrame] = {}

    for name, events, panels, spec_cfg, mode in specs:
        bundle = _replay_long(events, panels, spec_cfg, vol_target=0.08)
        sim = bundle["sim"]
        trades = sim["trades"]
        if mode == "long":
            daily = bundle["replay"]["daily"]
            net_15 = _replay_long(events, panels, spec_cfg, 0.08, cost_multiplier=1.5)["replay"]["daily"]["net_ret"]
            net_d1 = _replay_long(events, panels, spec_cfg, 0.08, delay_bars=1)["replay"]["daily"]["net_ret"]
        else:
            daily = replay_sector_residual(bundle["plans"], panels["open"], spec_cfg, vol_target=0.08)["daily"]
            # Cost and delay stress reuse the same funded lots for residual books.
            plans_15 = bundle["plans"]
            daily_15 = replay_sector_residual(plans_15, panels["open"], spec_cfg, vol_target=0.08, cost_multiplier=1.5)["daily"]
            net_15 = daily_15["net_ret"]
            delayed = _replay_long(events, panels, spec_cfg, 0.08, delay_bars=1)
            net_d1 = replay_sector_residual(delayed["plans"], panels["open"], spec_cfg, vol_target=0.08)["daily"]["net_ret"]

        if name == "V5_0_anchor_v4d":
            sr = _sharpe(daily["net_ret"])
            dd = _max_dd(daily["net_ret"])
            print(f"[RECON] {name} SR={sr:.4f} DD={dd*100:.2f}%")
            assert abs(sr - 0.9889) < 0.005, sr
            assert abs(dd - (-0.1123)) < 0.002, dd

        extra = {
            "sr_1_5x": round(_sharpe(net_15), 4),
            "sr_delay_1d": round(_sharpe(net_d1), 4),
            "dsr_n7": deflated_sharpe_ratio(daily["net_ret"], n_trials=7)["dsr"],
            "mode": mode,
            "n_candidates": len(events),
        }
        # Residual expectancy: use long-lot net returns as a disclosed proxy only if residual lots match.
        row = _metrics_row(name, trades, daily, panels["open"].index, bundle["spy_open_ret"], extra)
        if mode == "residual":
            row["expectancy_bps"] = round(float(daily["net_ret"].mean() * 10_000.0 * 20.0), 2)
        rows.append(row)
        curves[name] = daily["net_ret"]
        ledgers[name] = trades
        trades.to_csv(OUT_DIR / f"{name}_ledger.csv", index=False)
        print(
            f"{name:28s} tr={row['n_trades']:4d} ({row['trades_per_week']:.2f}/wk) "
            f"SR={row['net_sharpe']:.3f} frz={row['frozen_25_26_sr']:.3f} "
            f"DD={row['max_dd_pct']:.2f}% 1.5x={row['sr_1_5x']:.3f} beta={row['spy_beta']:.3f}"
        )

    comp = pd.DataFrame(rows)
    comp.to_csv(REPORT_DIR / "STRATEGY_COMPARISON_V5.csv", index=False)
    comp.to_csv(REPORT_DIR / "TRIAL_REGISTRY_V5.csv", index=False)

    best = comp.sort_values("net_sharpe", ascending=False).iloc[0]
    verdict = "RESEARCH_CANDIDATE_NOT_READY"
    ready = comp[
        (comp["freq_pass_1_5"])
        & (comp["net_sharpe"] >= 1.50)
        & (comp["max_dd_pct"] >= -12.0)
        & (comp["expectancy_bps"] > 0)
        & (comp["sr_1_5x"] > 0)
    ]
    if not ready.empty:
        verdict = "RESEARCH_CANDIDATE_MEETS_USER_GATES"

    spy = (panels_121["open"]["SPY"].shift(-1) / panels_121["open"]["SPY"] - 1.0).fillna(0.0)
    decision = [
        "# Event Alpha V5 — Decision Report",
        "",
        f"**Verdict:** `{verdict}`",
        "",
        "Retrospective. Protocol frozen in `PROTOCOL_V5.md` before these results.",
        "User gates: frequency `>= 1.50`/week, Sharpe target `1.50`, drawdown magnitude `<= 12%`.",
        "",
        f"- SPY buy-and-hold Sharpe `{_sharpe(spy):.4f}`, CAGR `{_cagr(spy)*100:.2f}%`, Max DD `{_max_dd(spy)*100:.2f}%`",
        f"- Highest Sharpe: `{best['strategy']}` SR `{best['net_sharpe']}` , `{best['trades_per_week']}` /wk, DD `{best['max_dd_pct']}%`",
        "",
        "## Comparison",
        "",
        "```",
        comp.to_string(index=False),
        "```",
        "",
        "## Gates",
        "",
    ]
    for _, r in comp.iterrows():
        n, ok = _gate_count(r)
        decision.append(f"- `{r['strategy']}`: `{n}/5` ({', '.join(ok) if ok else 'none'})")
    (REPORT_DIR / "DECISION_V5.md").write_text("\n".join(decision) + "\n", encoding="utf-8")

    yearly_rows = []
    for name, net in curves.items():
        for year, s in net.groupby(net.index.year):
            yearly_rows.append(
                {
                    "strategy": name,
                    "year": int(year),
                    "net_sharpe": round(_sharpe(s), 4),
                    "ret_pct": round(float((1.0 + s).prod() - 1.0) * 100.0, 2),
                }
            )
    pd.DataFrame(yearly_rows).to_csv(REPORT_DIR / "YEARLY_V5.csv", index=False)

    manifest = {
        "runtime_sec": round(time.time() - t0, 2),
        "n_universe": int(len(universe)),
        "n_earnings": int(len(earn)),
        "form4_sha256": hashlib.sha256((OUT_DIR / "sec_form4_purchases.parquet").read_bytes()).hexdigest(),
        "ohlcv_sha256": hashlib.sha256((OUT_DIR / "ohlcv_sp500_2016_2026.parquet").read_bytes()).hexdigest(),
        "verdict": verdict,
    }
    (OUT_DIR / "manifest_v5.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Finished V5 in {time.time() - t0:.1f}s verdict={verdict}")


if __name__ == "__main__":
    main()
