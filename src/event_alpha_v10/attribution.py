"""Physical reconciliation, funded-event attribution, and alpha independence diagnostics."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha_v81.attribution import reconcile_book, sleeve_pnl_from_holdings


def count_funded_equity_events(
    eq_weights: pd.DataFrame,
    base_plans: list,
    fund_plans: dict[str, list],
    calendar: pd.DatetimeIndex,
    tol: float = 1e-8,
) -> pd.DataFrame:
    """Count genuinely distinct funded economic equity events across base and fundamental sleeves."""
    n = len(calendar)
    if eq_weights.empty:
        return pd.DataFrame(columns=["event_id", "ticker", "sleeve", "execution_date", "exit_date", "applied_notional", "asset_type", "is_new_event"])
    rows = []
    all_plans = list(base_plans)
    for sl_list in fund_plans.values():
        all_plans.extend(sl_list)
    for lot in all_plans:
        entry = int(lot.entry_idx)
        exit_i = min(int(lot.exit_idx), n - 1)
        if entry >= n - 1 or exit_i <= entry:
            continue
        tk = str(lot.ticker)
        if tk not in eq_weights.columns:
            continue
        w_ent = float(eq_weights.iat[entry, eq_weights.columns.get_loc(tk)])
        if w_ent <= tol:
            continue
        rows.append(
            {
                "event_id": f"{lot.sleeve}::{lot.trade_id}",
                "ticker": tk,
                "sleeve": str(lot.sleeve),
                "execution_date": calendar[entry],
                "exit_date": calendar[exit_i],
                "applied_notional": w_ent,
                "asset_type": "equity",
                "is_new_event": True,
            }
        )
    if not rows:
        return pd.DataFrame(columns=["event_id", "ticker", "sleeve", "execution_date", "exit_date", "applied_notional", "asset_type", "is_new_event"])
    df = pd.DataFrame(rows)
    df = df.drop_duplicates(subset=["event_id"]).sort_values(["execution_date", "event_id"]).reset_index(drop=True)
    return df


def reconcile_v10_book(book: dict, eq_cols: list[str], etf_cols: list[str], opens_all: pd.DataFrame) -> dict:
    """Reconcile exact dollar NAV change against equity net + ETF net + cash interest."""
    holdings = book["holdings"]
    used_eq = [c for c in eq_cols if c in holdings.columns]
    used_et = [c for c in etf_cols if c in holdings.columns]
    sleeve = sleeve_pnl_from_holdings(holdings, opens_all, used_eq, used_et)
    trades = book["trades"]
    if trades is not None and not trades.empty:
        eq_fees = float(trades.loc[trades["ticker"].isin(used_eq), "fee"].sum())
        et_fees = float(trades.loc[trades["ticker"].isin(used_et), "fee"].sum())
    else:
        eq_fees = 0.0
        et_fees = 0.0
    recon = reconcile_book(
        sleeve["equity_gross"] - eq_fees,
        sleeve["etf_gross"] - et_fees,
        float(book["interest"]),
        float(book["ending_nav"] - 100_000.0),
    )
    recon["equity_gross"] = sleeve["equity_gross"]
    recon["etf_gross"] = sleeve["etf_gross"]
    recon["equity_fees"] = eq_fees
    recon["etf_fees"] = et_fees
    return recon


def compute_alpha_independence(
    sleeve_daily_rets: dict[str, pd.Series],
    sleeve_events: dict[str, list],
    v9_daily: dict[str, pd.Series],
    spy_ret: pd.Series,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compute correlation matrix and independence diagnostics for S10/S11/S12 vs existing sleeves & V9."""
    all_series: dict[str, pd.Series] = {}
    for k, s in sleeve_daily_rets.items():
        all_series[k] = s.astype(float)
    for k, s in v9_daily.items():
        all_series[k] = s.astype(float)
    all_series["SPY"] = spy_ret.astype(float)

    df_d = pd.DataFrame(all_series).fillna(0.0)
    corr_daily = df_d.corr()
    df_m = (1.0 + df_d).groupby(df_d.index.to_period("M")).prod() - 1.0
    neg_spy_m = df_m.loc[df_m["SPY"] < 0]

    rows = []
    for fund_k in ("S10", "S11", "S12"):
        if fund_k not in df_d.columns:
            continue
        f_ser = df_d[fund_k]
        f_std = float(f_ser.std(ddof=1))
        if f_std <= 1e-12:
            rows.append({"sleeve": fund_k, "status": "NO_ACTIVE_RETURNS"})
            continue
        spy_var = float(df_d["SPY"].var(ddof=1))
        beta = float(f_ser.cov(df_d["SPY"]) / spy_var) if spy_var > 1e-12 else np.nan
        f_tks = {(e.ticker, e.signal_date.strftime("%Y-%m")) for e in sleeve_events.get(fund_k, [])}
        f_only_tks = {e.ticker for e in sleeve_events.get(fund_k, [])}
        base_v90_tks = {e.ticker for e in sleeve_events.get("V9_EQUITY", [])}
        base_v90_pairs = {(e.ticker, e.signal_date.strftime("%Y-%m")) for e in sleeve_events.get("V9_EQUITY", [])}
        roll_252 = f_ser.rolling(252).corr(df_d["V9_0"]).dropna() if "V9_0" in df_d.columns else pd.Series(dtype=float)

        rows.append(
            {
                "sleeve": fund_k,
                "status": "OK",
                "n_events": len(sleeve_events.get(fund_k, [])),
                "spy_beta": round(beta, 4),
                "corr_daily_V9_0": round(float(f_ser.corr(df_d["V9_0"])), 4) if "V9_0" in df_d else np.nan,
                "corr_daily_V9_1": round(float(f_ser.corr(df_d["V9_1"])), 4) if "V9_1" in df_d else np.nan,
                "corr_daily_V9_2": round(float(f_ser.corr(df_d["V9_2"])), 4) if "V9_2" in df_d else np.nan,
                "corr_monthly_V9_0": round(float(df_m[fund_k].corr(df_m["V9_0"])), 4) if "V9_0" in df_m else np.nan,
                "corr_neg_spy_m_V9_0": round(float(neg_spy_m[fund_k].corr(neg_spy_m["V9_0"])), 4) if ("V9_0" in neg_spy_m and len(neg_spy_m) > 5) else np.nan,
                "rolling_252_corr_min": round(float(roll_252.min()), 4) if not roll_252.empty else np.nan,
                "rolling_252_corr_max": round(float(roll_252.max()), 4) if not roll_252.empty else np.nan,
                "common_issuer_pct": round(100.0 * len(f_only_tks & base_v90_tks) / max(len(f_only_tks), 1), 1),
                "event_month_overlap_pct": round(100.0 * len(f_tks & base_v90_pairs) / max(len(f_tks), 1), 1),
                "active_days_pct": round(100.0 * float((f_ser != 0.0).mean()), 1),
            }
        )
    return corr_daily, pd.DataFrame(rows)
