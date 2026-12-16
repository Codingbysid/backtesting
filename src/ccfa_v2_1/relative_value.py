"""Phase 5 independent relative-value tanker pairs research with causal rolling hedge ratios."""

from __future__ import annotations

import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller

from src.ccfa_v2.diagnostics import summarize
from src.ccfa_v2.execution import build_trade_ledger, evaluate_strategy

DEFAULT_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("FRO", "DHT", "Crude-Crude"),
    ("FRO", "TNK", "Crude-Crude"),
    ("FRO", "INSW", "Crude-Crude"),
    ("DHT", "TNK", "Crude-Crude"),
    ("DHT", "INSW", "Crude-Crude"),
    ("TNK", "INSW", "Crude-Crude"),
    ("STNG", "TRMD", "Product-Product"),
    ("STNG", "ASC", "Product-Product"),
    ("TRMD", "ASC", "Product-Product"),
    ("FRO", "STNG", "Cross-Segment"),
)

DEFAULT_BORROW_BPS_ANNUAL = 200.0


def causal_rolling_ols_spread(
    close_a: pd.Series,
    close_b: pd.Series,
    window: int = 60,
    min_periods: int = 45,
) -> pd.DataFrame:
    """
    Estimate strictly causal rolling OLS `log(A) = alpha + beta * log(B)` using
    observations up to and including close t (never t+1 or later).
    """
    la = np.log(pd.to_numeric(close_a, errors="coerce")).to_numpy(dtype=float)
    lb = np.log(pd.to_numeric(close_b, errors="coerce")).to_numpy(dtype=float)
    n = len(la)
    alphas = np.full(n, np.nan)
    betas = np.full(n, np.nan)
    spreads = np.full(n, np.nan)

    for i in range(min_periods - 1, n):
        start = max(0, i - window + 1)
        x = lb[start : i + 1]
        y = la[start : i + 1]
        mask = np.isfinite(x) & np.isfinite(y)
        if mask.sum() < min_periods:
            continue
        xm = x[mask]
        ym = y[mask]
        var_x = float(np.var(xm, ddof=1))
        if var_x <= 1e-12:
            continue
        beta = float(np.cov(xm, ym, ddof=1)[0, 1] / var_x)
        beta = float(np.clip(beta, 0.25, 2.50))
        alpha = float(np.mean(ym) - beta * np.mean(xm))
        alphas[i] = alpha
        betas[i] = beta
        spreads[i] = float(la[i] - (alpha + beta * lb[i]))

    s_series = pd.Series(spreads, index=close_a.index, name="spread")
    mu = s_series.rolling(window, min_periods=min_periods).mean()
    sd = s_series.rolling(window, min_periods=min_periods).std(ddof=1).replace(0.0, np.nan)
    z_series = (s_series - mu) / sd

    return pd.DataFrame(
        {
            "alpha": alphas,
            "beta": betas,
            "spread": s_series,
            "z": z_series,
        },
        index=close_a.index,
    )


def _estimate_half_life(spread: pd.Series) -> float:
    clean = spread.dropna()
    if len(clean) < 30:
        return float("nan")
    lag = clean.shift(1).iloc[1:].to_numpy(dtype=float)
    diff = clean.diff().iloc[1:].to_numpy(dtype=float)
    var_lag = float(np.var(lag, ddof=1))
    if var_lag <= 1e-12:
        return float("inf")
    phi = float(np.cov(lag, diff, ddof=1)[0, 1] / var_lag)
    if phi >= 0.0 or phi <= -1.0:
        return float("inf")
    return float(-np.log(2.0) / np.log(1.0 + phi))


def generate_rv_weights(
    rv_df: pd.DataFrame,
    ticker_a: str,
    ticker_b: str,
    entry_z: float = 2.0,
    exit_z: float = 0.5,
    max_hold: int = 10,
) -> pd.DataFrame:
    """
    Generate causal mean-reversion pair weights with exit band and time stop.
    Exposure is normalized so |w_A| + |w_B| = 1.0 using causal beta_t at entry.
    """
    z_arr = rv_df["z"].to_numpy(dtype=float)
    b_arr = rv_df["beta"].to_numpy(dtype=float)
    n = len(rv_df)
    w_a = np.zeros(n, dtype=float)
    w_b = np.zeros(n, dtype=float)

    pos_dir = 0  # +1 = long spread (+A, -B); -1 = short spread (-A, +B)
    held_days = 0
    cur_wa = 0.0
    cur_wb = 0.0

    for i in range(n):
        zi = z_arr[i]
        bi = b_arr[i]
        if pos_dir != 0:
            held_days += 1
            exit_hit = (
                not np.isfinite(zi)
                or held_days >= max_hold
                or (pos_dir == 1 and zi >= -exit_z)
                or (pos_dir == -1 and zi <= exit_z)
            )
            if exit_hit:
                pos_dir = 0
                held_days = 0
                cur_wa = 0.0
                cur_wb = 0.0
            else:
                w_a[i] = cur_wa
                w_b[i] = cur_wb
                continue

        if np.isfinite(zi) and np.isfinite(bi):
            if zi <= -entry_z:
                pos_dir = 1
                held_days = 0
                denom = 1.0 + abs(bi)
                cur_wa = 1.0 / denom
                cur_wb = -abs(bi) / denom
            elif zi >= entry_z:
                pos_dir = -1
                held_days = 0
                denom = 1.0 + abs(bi)
                cur_wa = -1.0 / denom
                cur_wb = abs(bi) / denom
            w_a[i] = cur_wa
            w_b[i] = cur_wb

    return pd.DataFrame({ticker_a: w_a, ticker_b: w_b}, index=rv_df.index)


def run_relative_value_study(
    opens_full: pd.DataFrame,
    closes_full: pd.DataFrame,
    eval_index: pd.DatetimeIndex,
    cost_map: dict[str, float],
    borrow_bps_annual: float = DEFAULT_BORROW_BPS_ANNUAL,
    pairs: tuple[tuple[str, str, str], ...] = DEFAULT_PAIRS,
    n_random: int = 200,
) -> tuple[pd.DataFrame, dict[str, pd.DataFrame], dict[str, pd.DataFrame]]:
    """
    Phase 5: Evaluate all tanker pairs with causal rolling hedge ratios, stationarity &
    structural break diagnostics, transaction + borrow costs, and randomized controls.
    """
    eval_idx = opens_full.index.intersection(eval_index)
    eval_opens = opens_full.loc[eval_idx]

    rows: list[dict] = []
    weights_map: dict[str, pd.DataFrame] = {}
    paths_map: dict[str, pd.DataFrame] = {}

    for a, b, segment in pairs:
        if a not in closes_full.columns or b not in closes_full.columns:
            continue
        rv_full = causal_rolling_ols_spread(closes_full[a], closes_full[b], window=60, min_periods=45)
        rv_eval = rv_full.loc[eval_idx]

        clean_spread = rv_eval["spread"].dropna()
        adf_p = float(adfuller(clean_spread, autolag="AIC")[1]) if len(clean_spread) >= 40 else float("nan")
        half_life = _estimate_half_life(clean_spread)

        mid = len(rv_eval) // 2
        b1 = rv_eval["beta"].iloc[:mid].dropna()
        b2 = rv_eval["beta"].iloc[mid:].dropna()
        s1 = rv_eval["spread"].iloc[:mid].dropna()
        s2 = rv_eval["spread"].iloc[mid:].dropna()
        beta_shift = float(b2.mean() - b1.mean()) if len(b1) and len(b2) else float("nan")
        spread_vol_ratio = float(s2.std(ddof=1) / s1.std(ddof=1)) if len(s1) > 5 and len(s2) > 5 and s1.std(ddof=1) > 0 else float("nan")

        w = generate_rv_weights(rv_eval, a, b, entry_z=2.0, exit_z=0.5, max_hold=10)
        pair_costs = {a: float(cost_map[a]), b: float(cost_map[b])}
        pair_opens = eval_opens[[a, b]]

        path = evaluate_strategy(
            w, pair_opens, cost_multiplier=1.0, cost_bps=pair_costs, max_gross=1.0, max_name=0.85, borrow_bps_annual=borrow_bps_annual
        )
        ledger = build_trade_ledger(
            w, pair_opens, path=path, cost_multiplier=1.0, cost_bps=pair_costs, max_gross=1.0, max_name=0.85, borrow_bps_annual=borrow_bps_annual
        )
        stats = summarize(path, ledger=ledger)

        path_15 = evaluate_strategy(
            w, pair_opens, cost_multiplier=1.5, cost_bps=pair_costs, max_gross=1.0, max_name=0.85, borrow_bps_annual=borrow_bps_annual
        )
        stats_15 = summarize(path_15)
        path_20 = evaluate_strategy(
            w, pair_opens, cost_multiplier=2.0, cost_bps=pair_costs, max_gross=1.0, max_name=0.85, borrow_bps_annual=borrow_bps_annual
        )
        stats_20 = summarize(path_20)
        path_noborrow = evaluate_strategy(
            w, pair_opens, cost_multiplier=1.0, cost_bps=pair_costs, max_gross=1.0, max_name=0.85, borrow_bps_annual=0.0
        )
        stats_nb = summarize(path_noborrow)

        # Randomized matched-holding-period control
        n_entries = int(path["entry_from_flat"].sum())
        avg_hold = max(1, int(round(stats["avg_holding_sessions"]))) if n_entries > 0 else 1
        rng = np.random.default_rng(101)
        rand_sharpes = []
        n_bars = len(pair_opens)
        for _ in range(n_random):
            rw = pd.DataFrame(0.0, index=pair_opens.index, columns=[a, b])
            if n_entries > 0 and n_bars > avg_hold + 3:
                chosen = rng.choice(n_bars - avg_hold - 2, size=min(n_entries, n_bars - avg_hold - 2), replace=False)
                for start_i in sorted(chosen):
                    if rw.iloc[start_i].abs().sum() > 0:
                        continue
                    sign = 1.0 if rng.random() < 0.5 else -1.0
                    end_i = min(start_i + avg_hold, n_bars - 2)
                    rw.iloc[start_i:end_i, 0] = sign * 0.50
                    rw.iloc[start_i:end_i, 1] = -sign * 0.50
            rp = evaluate_strategy(
                rw, pair_opens, cost_multiplier=1.0, cost_bps=pair_costs, max_gross=1.0, max_name=0.85, borrow_bps_annual=borrow_bps_annual
            )
            rand_sharpes.append(summarize(rp)["sharpe_net"])
        rand_p = float(np.mean(np.asarray(rand_sharpes) >= stats["sharpe_net"])) if rand_sharpes else float("nan")

        pair_name = f"RV_{a}_{b}"
        weights_map[pair_name] = w
        paths_map[pair_name] = path

        rows.append(
            {
                "pair": pair_name,
                "ticker_a": a,
                "ticker_b": b,
                "segment": segment,
                "beta_mean": float(rv_eval["beta"].mean()),
                "beta_std": float(rv_eval["beta"].std(ddof=1)),
                "beta_iqr": float(rv_eval["beta"].quantile(0.75) - rv_eval["beta"].quantile(0.25)),
                "beta_shift_h2_minus_h1": beta_shift,
                "spread_vol_ratio_h2_h1": spread_vol_ratio,
                "adf_pvalue": adf_p,
                "half_life_sessions": half_life,
                "sharpe_gross": stats["sharpe_gross"],
                "sharpe_net": stats["sharpe_net"],
                "sharpe_no_borrow": stats_nb["sharpe_net"],
                "sharpe_1_5x": stats_15["sharpe_net"],
                "sharpe_2_0x": stats_20["sharpe_net"],
                "cagr": stats["cagr"],
                "max_drawdown": stats["max_drawdown"],
                "completed_episodes": stats["completed_episodes"],
                "entries_per_week": stats["entries_per_week"],
                "avg_holding_sessions": stats["avg_holding_sessions"],
                "expectancy": stats["expectancy"],
                "annual_cost": stats["annual_cost"],
                "random_p_value": rand_p,
            }
        )

    return pd.DataFrame(rows), weights_map, paths_map
