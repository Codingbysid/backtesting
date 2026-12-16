"""Phase 4 tanker universe expansion: data audit, tiered costs, independent fade tests, and portfolio risk."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from src.ccfa_v2.diagnostics import horizon_book_returns, nonoverlapping_events, summarize
from src.ccfa_v2.execution import build_trade_ledger, evaluate_strategy

EXPANDED_TICKERS = ("FRO", "STNG", "DHT", "TNK", "INSW", "ASC", "TRMD", "USO")
TANKER_TICKERS = ("FRO", "STNG", "DHT", "TNK", "INSW", "ASC", "TRMD")

TANKER_PROFILES = {
    "FRO": ("Crude/Mixed (VLCC/Suezmax/LR2)", "Easy to locate"),
    "STNG": ("Product (MR/LR2)", "Easy to locate"),
    "DHT": ("Crude (VLCC pure play)", "Moderate/Easy"),
    "TNK": ("Crude (Suezmax/Aframax)", "Moderate"),
    "INSW": ("Crude & Product", "Moderate"),
    "ASC": ("Product/Chemical (MR)", "Small-cap / tighter locate"),
    "TRMD": ("Product (MR/LR, FPI/ADR)", "Moderate / dividend caveats"),
    "USO": ("WTI Crude Oil ETF (Benchmark)", "Easy / ETF borrow"),
}


def assign_cost_bps(ticker: str, median_adv_usd: float) -> float:
    if ticker == "USO":
        return 5.0
    if median_adv_usd >= 20_000_000.0:
        return 25.0
    if median_adv_usd >= 5_000_000.0:
        return 30.0
    return 40.0


def load_or_fetch_universe(
    cache_path: Path,
    start_date: str = "2023-09-01",
    end_date: str = "2026-12-17",
    force_refresh: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Load or fetch adjusted Open, Close, Volume, and Action counts for all 8 tickers.

    Returns (opens, closes, volumes, actions_summary_df) with strictly real rows (no fabricated prices).
    """
    if cache_path.exists() and not force_refresh:
        raw = pd.read_parquet(cache_path)
    else:
        import yfinance as yf

        frames = []
        action_rows = []
        for ticker in EXPANDED_TICKERS:
            hist = yf.Ticker(ticker).history(start=start_date, end=end_date, auto_adjust=True, actions=True)
            if hist.empty:
                raise RuntimeError(f"yfinance returned empty history for {ticker}")
            hist.index = pd.to_datetime(hist.index).tz_localize(None).normalize()
            hist = hist[~hist.index.duplicated(keep="last")].sort_index()
            sub = pd.DataFrame(
                {
                    f"open_{ticker}": pd.to_numeric(hist["Open"], errors="coerce"),
                    f"close_{ticker}": pd.to_numeric(hist["Close"], errors="coerce"),
                    f"volume_{ticker}": pd.to_numeric(hist["Volume"], errors="coerce"),
                    f"div_{ticker}": pd.to_numeric(hist.get("Dividends", 0.0), errors="coerce").fillna(0.0),
                    f"split_{ticker}": pd.to_numeric(hist.get("Stock Splits", 0.0), errors="coerce").fillna(0.0),
                },
                index=hist.index,
            )
            frames.append(sub)
        raw = pd.concat(frames, axis=1).sort_index()
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        raw.to_parquet(cache_path)

    opens = raw[[f"open_{t}" for t in EXPANDED_TICKERS]].rename(columns=lambda c: c.replace("open_", ""))
    closes = raw[[f"close_{t}" for t in EXPANDED_TICKERS]].rename(columns=lambda c: c.replace("close_", ""))
    volumes = raw[[f"volume_{t}" for t in EXPANDED_TICKERS]].rename(columns=lambda c: c.replace("volume_", ""))

    # Drop dates where any ticker lacks a valid positive Open/Close (never fabricate prices).
    valid = (
        np.isfinite(opens.to_numpy()).all(axis=1)
        & (opens > 0).all(axis=1).to_numpy()
        & np.isfinite(closes.to_numpy()).all(axis=1)
        & (closes > 0).all(axis=1).to_numpy()
    )
    opens = opens.loc[valid].copy()
    closes = closes.loc[valid].copy()
    volumes = volumes.loc[valid].copy()

    action_rows = []
    for t in EXPANDED_TICKERS:
        div_col = f"div_{t}"
        split_col = f"split_{t}"
        n_divs = int((raw.loc[opens.index, div_col] > 0).sum()) if div_col in raw.columns else 0
        n_splits = int((raw.loc[opens.index, split_col] > 0).sum()) if split_col in raw.columns else 0
        adv = float((closes[t] * volumes[t]).median())
        seg, short_note = TANKER_PROFILES[t]
        action_rows.append(
            {
                "ticker": t,
                "segment": seg,
                "start_date": str(opens.index.min().date()),
                "end_date": str(opens.index.max().date()),
                "n_sessions": int(len(opens)),
                "median_adv_usd": adv,
                "cost_bps_oneway": assign_cost_bps(t, adv),
                "n_dividends": n_divs,
                "n_splits": n_splits,
                "eligible": adv >= 5_000_000.0 and len(opens) >= 250,
                "short_availability": short_note,
            }
        )
    audit_df = pd.DataFrame(action_rows)
    return opens, closes, volumes, audit_df


def _fade_weights_for_ticker(
    scores: pd.DataFrame,
    ticker: str,
    news_thresh: float,
    hold: int,
) -> tuple[pd.DataFrame, pd.Series]:
    news_ok = scores["news_ok"].eq(True).fillna(False) if "news_ok" in scores.columns else pd.Series(True, index=scores.index)
    news = pd.to_numeric(scores["news_z"], errors="coerce").where(news_ok)
    buoy = pd.to_numeric(scores["buoy_phys_z"], errors="coerce")
    stale = pd.to_numeric(scores["buoy_staleness_days"], errors="coerce")
    ready = stale.between(0, 3).fillna(False) & buoy.notna() & news.notna()
    warm = pd.Series(np.arange(len(scores)) >= 9, index=scores.index)
    gate = ready & warm & news.ge(news_thresh)

    left = 0
    rows = []
    for flag in gate.to_numpy(dtype=bool):
        if left > 0:
            left -= 1
            rows.append((0.50, -0.50))
        elif flag:
            left = hold - 1
            rows.append((0.50, -0.50))
        else:
            rows.append((0.0, 0.0))
    w = pd.DataFrame(rows, index=scores.index, columns=[ticker, "USO"])
    return w, gate


def run_universe_expansion_study(
    scores: pd.DataFrame,
    opens_u: pd.DataFrame,
    audit_df: pd.DataFrame,
) -> dict[str, pd.DataFrame]:
    """
    Phase 4: Test the headline fade independently on every eligible tanker,
    compute unconditional & conditional correlations, marginal risk, and incremental Sharpe.
    """
    common_idx = scores.index.intersection(opens_u.index)
    sc = scores.reindex(common_idx)
    op = opens_u.reindex(common_idx)
    cost_map = dict(zip(audit_df["ticker"], audit_df["cost_bps_oneway"]))

    eligible_tankers = [t for t in TANKER_TICKERS if bool(audit_df.loc[audit_df["ticker"] == t, "eligible"].iloc[0])]

    indiv_rows = []
    daily_paths = {}
    for news_thresh in (2.0, 1.5):
        hold = 5
        for ticker in eligible_tankers:
            w, gate = _fade_weights_for_ticker(sc, ticker, news_thresh=news_thresh, hold=hold)
            t_costs = {ticker: cost_map[ticker], "USO": cost_map["USO"]}
            path = evaluate_strategy(w, op[[ticker, "USO"]], cost_bps=t_costs)
            ledger = build_trade_ledger(w, op[[ticker, "USO"]], path=path, cost_bps=t_costs)
            stats = summarize(path, ledger=ledger)

            book = {ticker: 0.50, "USO": -0.50}
            rt_cost = 2.0 * (0.50 * cost_map[ticker] + 0.50 * cost_map["USO"]) / 10_000.0
            evt_dates = nonoverlapping_events(sc.index[gate], op.index, hold)
            evt_net = (horizon_book_returns(op[[ticker, "USO"]], book, hold) - rt_cost).reindex(evt_dates).dropna()

            indiv_rows.append(
                {
                    "ticker": ticker,
                    "news_thresh": news_thresh,
                    "hold": hold,
                    "cost_bps_oneway": cost_map[ticker],
                    "n_nonov_events": int(len(evt_net)),
                    "event_mean_net": float(evt_net.mean()) if len(evt_net) else np.nan,
                    "event_hit_rate": float((evt_net > 0).mean()) if len(evt_net) else np.nan,
                    "sharpe_net": stats["sharpe_net"],
                    "sharpe_gross": stats["sharpe_gross"],
                    "cagr": stats["cagr"],
                    "max_drawdown": stats["max_drawdown"],
                    "expectancy": stats["expectancy"],
                    "completed_episodes": stats["completed_episodes"],
                }
            )
            if news_thresh == 2.0:
                daily_paths[ticker] = path["net_return"]

    indiv_df = pd.DataFrame(indiv_rows)

    # Return correlations (unconditional next-open returns & conditional during news >= 1.5)
    next_open_ret = op.shift(-2).div(op.shift(-1)).sub(1.0).iloc[:-2]
    uncond_corr = next_open_ret[list(EXPANDED_TICKERS)].corr()
    news_ok = sc["news_ok"].eq(True).fillna(False) if "news_ok" in sc.columns else pd.Series(True, index=sc.index)
    event_mask = news_ok & (pd.to_numeric(sc["news_z"], errors="coerce") >= 1.5)
    event_idx = next_open_ret.index.intersection(sc.index[event_mask])
    cond_corr = next_open_ret.loc[event_idx, list(EXPANDED_TICKERS)].corr() if len(event_idx) >= 5 else uncond_corr * np.nan

    # Equal-weight multi-tanker fade basket vs FRO/USO baseline (both at news >= 2.0, hold 5, gross = 1.0)
    base_w, base_gate = _fade_weights_for_ticker(sc, "FRO", news_thresh=2.0, hold=5)
    base_path = evaluate_strategy(base_w, op[["FRO", "USO"]], cost_bps={"FRO": cost_map["FRO"], "USO": cost_map["USO"]})
    base_stats = summarize(base_path, ledger=build_trade_ledger(base_w, op[["FRO", "USO"]], path=base_path, cost_bps={"FRO": cost_map["FRO"], "USO": cost_map["USO"]}))

    # Crude-only basket (FRO, DHT, TNK, INSW) + Full eligible tanker basket vs USO
    crude_names = [t for t in ("FRO", "DHT", "TNK", "INSW") if t in eligible_tankers]
    baskets = {
        "FRO_only_baseline": ["FRO"],
        "Crude_tanker_basket_4": crude_names,
        "All_tanker_basket_7": eligible_tankers,
    }
    portfolio_rows = []
    for b_name, names in baskets.items():
        w_full = pd.DataFrame(0.0, index=op.index, columns=list(names) + ["USO"])
        active = base_w["FRO"] > 0
        leg_long = 0.50 / len(names)
        for t in names:
            w_full.loc[active, t] = leg_long
        w_full.loc[active, "USO"] = -0.50
        b_costs = {t: cost_map[t] for t in w_full.columns}
        b_path = evaluate_strategy(w_full, op[w_full.columns], cost_bps=b_costs)
        b_ledger = build_trade_ledger(w_full, op[w_full.columns], path=b_path, cost_bps=b_costs)
        b_stats = summarize(b_path, ledger=b_ledger)
        portfolio_rows.append(
            {
                "portfolio": b_name,
                "n_tankers": len(names),
                "independent_economic_events": b_stats["completed_episodes"],
                "sharpe_net": b_stats["sharpe_net"],
                "incremental_net_sharpe": b_stats["sharpe_net"] - base_stats["sharpe_net"],
                "cagr": b_stats["cagr"],
                "max_drawdown": b_stats["max_drawdown"],
                "expectancy": b_stats["expectancy"],
                "annual_cost": b_stats["annual_cost"],
            }
        )

    # Marginal risk contribution across the 7 individual fade books (equal weight 1/7 each)
    strat_rets = pd.DataFrame(daily_paths).dropna()
    cov = strat_rets.cov() * 252.0
    w_eq = np.full(len(strat_rets.columns), 1.0 / len(strat_rets.columns))
    port_vol = float(np.sqrt(w_eq @ cov.to_numpy() @ w_eq))
    mrc_vec = (cov.to_numpy() @ w_eq) / port_vol if port_vol > 0 else np.zeros(len(w_eq))
    mrc_df = pd.DataFrame(
        {
            "ticker": strat_rets.columns,
            "equal_weight": w_eq,
            "marginal_risk_contrib": mrc_vec,
            "pct_risk_contrib": (w_eq * mrc_vec) / port_vol if port_vol > 0 else np.nan,
        }
    )

    return {
        "audit": audit_df,
        "individual_fade": indiv_df,
        "unconditional_corr": uncond_corr,
        "conditional_corr": cond_corr,
        "portfolio_contribution": pd.DataFrame(portfolio_rows),
        "marginal_risk": mrc_df,
    }
