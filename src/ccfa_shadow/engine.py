"""CCFA Shadow Execution Engine: P4, P6 & V1 identical-date forward comparison."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

import numpy as np
import pandas as pd

from src.ccfa_v3.panel_builder import ALL_EQUITIES, ETFS, TANKERS, compute_causal_scores
from src.ccfa_v3.strategies import build_v3_sleeves
from src.ccfa_v3.v22_nested import build_nested_rv_and_mixes, build_pair_books


def init_shadow_db(conn: sqlite3.Connection, strategy_name: str, initial_capital: float, forward_start_date: str) -> None:
    """Initialize isolated SQLite tables and enforce forward-only start invariant."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS shadow_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS pair_selection_log (
            decision_start TEXT PRIMARY KEY,
            train_through TEXT NOT NULL,
            decision_end TEXT NOT NULL,
            selected_pair TEXT NOT NULL,
            inner_best_sharpe_1_5x REAL,
            n_positive_pairs INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS decision_snapshots (
            signal_date TEXT NOT NULL,
            strategy_name TEXT NOT NULL,
            run_ts_utc TEXT NOT NULL,
            selected_pair TEXT NOT NULL,
            gross_target REAL NOT NULL,
            net_target REAL NOT NULL,
            buoy_phys_z REAL,
            buoy_staleness_days INTEGER,
            news_z REAL,
            weights_json TEXT NOT NULL,
            PRIMARY KEY (signal_date, strategy_name)
        );

        CREATE TABLE IF NOT EXISTS daily_signals (
            signal_date TEXT PRIMARY KEY,
            run_ts_utc TEXT NOT NULL,
            selected_pair TEXT NOT NULL,
            gross_target REAL NOT NULL,
            net_target REAL NOT NULL,
            buoy_phys_z REAL,
            buoy_staleness_days INTEGER,
            news_z REAL,
            weights_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS executions (
            exec_id TEXT PRIMARY KEY,
            exec_date TEXT NOT NULL,
            signal_date TEXT NOT NULL,
            ticker TEXT NOT NULL,
            prev_weight REAL NOT NULL,
            new_weight REAL NOT NULL,
            delta_weight REAL NOT NULL,
            fill_open_price REAL NOT NULL,
            fee_bps REAL NOT NULL,
            fee_ret REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS daily_nav (
            date TEXT PRIMARY KEY,
            gross_exposure REAL NOT NULL,
            net_exposure REAL NOT NULL,
            gross_ret REAL NOT NULL,
            fee_ret REAL NOT NULL,
            borrow_ret REAL NOT NULL,
            total_cost_ret REAL NOT NULL,
            net_ret REAL NOT NULL,
            nav REAL NOT NULL,
            peak_nav REAL NOT NULL,
            drawdown_pct REAL NOT NULL
        );
        """
    )

    existing = dict(conn.execute("SELECT key, value FROM shadow_meta").fetchall())
    if "strategy_name" in existing and existing["strategy_name"] != strategy_name:
        raise ValueError(
            f"SQLite DB belongs to {existing['strategy_name']!r}, refusing {strategy_name!r}"
        )
    if "forward_start_date" in existing and forward_start_date < existing["forward_start_date"]:
        raise ValueError(
            f"Historical backfilling forbidden: requested start {forward_start_date} "
            f"< locked forward_start_date {existing['forward_start_date']}"
        )
    if not existing:
        conn.executemany(
            "INSERT INTO shadow_meta (key, value) VALUES (?, ?)",
            [
                ("strategy_name", strategy_name),
                ("initial_capital", f"{float(initial_capital):.6f}"),
                ("forward_start_date", forward_start_date),
                ("created_at_utc", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")),
            ],
        )
    conn.commit()


def compute_validated_ccfa_books(
    market_cache_path: Path = Path("outputs/ccfa_v3/v3_market_cache.parquet"),
    osint_path: Path = Path("outputs/osint_us_gulf_5y.parquet"),
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Reproduce exact validated P4_80_20_basket_rv, P6_70_30_mod_rv, and V1_production
    weight matrices plus point-in-time pair selection log using strictly causal inputs.
    """
    raw_mkt = pd.read_parquet(market_cache_path)
    raw_mkt.index = pd.to_datetime(raw_mkt.index).tz_localize(None).normalize()
    raw_mkt = raw_mkt[~raw_mkt.index.duplicated(keep="last")].sort_index()

    osint_panel = pd.read_parquet(osint_path)
    osint_panel.index = pd.to_datetime(osint_panel.index).tz_localize(None).normalize()

    # Anchor session calendar on SPY + FRO valid positive bars from 2024-01-02 (V3 baseline)
    spy_ok = raw_mkt["open_SPY"].gt(0) & raw_mkt["close_SPY"].gt(0)
    fro_ok = raw_mkt["open_FRO"].gt(0) & raw_mkt["close_FRO"].gt(0)
    all_sessions = raw_mkt.index[spy_ok & fro_ok].sort_values().unique()
    eval_sessions = all_sessions[all_sessions >= pd.Timestamp("2024-01-02")]

    # Include ETFs + Tankers needed for V1 / P4 / P6 (exact V3 rules)
    base_tickers = [t for t in dict.fromkeys(list(ETFS) + list(TANKERS)) if f"open_{t}" in raw_mkt.columns]
    valid_tickers: list[str] = []
    for t in base_tickers:
        o = raw_mkt.loc[eval_sessions, f"open_{t}"]
        c = raw_mkt.loc[eval_sessions, f"close_{t}"]
        if not (o.isna().any() or c.isna().any() or (o <= 0).any() or (c <= 0).any()):
            valid_tickers.append(t)

    opens = pd.DataFrame({t: raw_mkt.loc[eval_sessions, f"open_{t}"].astype(float) for t in valid_tickers}, index=eval_sessions)
    closes = pd.DataFrame({t: raw_mkt.loc[eval_sessions, f"close_{t}"].astype(float) for t in valid_tickers}, index=eval_sessions)
    eligible = pd.DataFrame(0, index=eval_sessions, columns=valid_tickers, dtype=int)
    cost_bps = pd.DataFrame(0.0, index=eval_sessions, columns=valid_tickers, dtype=float)
    borrow_bps = pd.DataFrame(0.0, index=eval_sessions, columns=valid_tickers, dtype=float)
    kind = pd.DataFrame("etf", index=eval_sessions, columns=valid_tickers, dtype=object)

    etf_set = set(ETFS)
    tanker_set = set(TANKERS)
    for t in valid_tickers:
        is_etf = t in etf_set
        cl_all = raw_mkt.loc[all_sessions, f"close_{t}"].astype(float)
        vol_all = raw_mkt.loc[all_sessions, f"volume_{t}"].astype(float)
        adv_lag20 = (cl_all * vol_all).shift(1).rolling(20, min_periods=10).median().loc[eval_sessions]
        if is_etf:
            kind[t] = "etf"
            cost_bps[t] = 5.0
            borrow_bps[t] = 50.0
            eligible[t] = np.where(adv_lag20.notna() & (adv_lag20 > 0), 1, 0)
        elif t in tanker_set:
            kind[t] = "stock"
            cost_bps[t] = np.where(adv_lag20 >= 20_000_000.0, 25.0, np.where(adv_lag20 >= 5_000_000.0, 30.0, 40.0))
            borrow_bps[t] = 200.0
            eligible[t] = np.where(adv_lag20.notna() & (adv_lag20 >= 3_000_000.0), 1, 0)
        else:
            kind[t] = "stock"
            cost_bps[t] = 15.0
            borrow_bps[t] = 200.0
            eligible[t] = np.where(adv_lag20.notna() & (adv_lag20 >= 20_000_000.0), 1, 0)

    scores = compute_causal_scores(osint_panel, eval_sessions)
    pairs = build_pair_books(closes, eligible, opens.columns)
    _, _, aux = build_v3_sleeves(opens, closes, eligible, kind, scores, pairs["FRO_INSW"] * 0.0)
    books, selection_log = build_nested_rv_and_mixes(
        aux["base"],
        aux["moderate"],
        aux["basket"],
        pairs,
        opens,
        cost_bps,
        borrow_bps,
        eligible,
    )
    return books, opens, cost_bps, borrow_bps, eligible, scores, selection_log


def _selected_pair_for_date(selection_log: pd.DataFrame, sig_date: str) -> str:
    if selection_log.empty:
        return "warmup"
    hit = selection_log[
        (selection_log["decision_start"] <= sig_date) & (selection_log["decision_end"] >= sig_date)
    ]
    if hit.empty:
        return "warmup"
    return str(hit.iloc[-1]["selected_pair"])


def run_shadow_account(
    db_path: Path,
    strategy_name: str,
    weights: pd.DataFrame,
    opens: pd.DataFrame,
    cost_bps: pd.DataFrame,
    borrow_bps: pd.DataFrame,
    scores: pd.DataFrame,
    selection_log: pd.DataFrame,
    forward_start_date: str,
    initial_capital: float = 100_000.0,
) -> dict[str, Any]:
    """
    Execute idempotent forward-only shadow updates for one strategy into its isolated SQLite DB.
    Never backfills profits before `forward_start_date` and settles strictly at Next-Open (`t+1` -> `t+2`).
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        init_shadow_db(conn, strategy_name, initial_capital, forward_start_date)

        # Persist point-in-time pair selection log (idempotent replace on primary key)
        if not selection_log.empty:
            pair_rows = [
                (
                    str(r["decision_start"]),
                    str(r["train_through"]),
                    str(r["decision_end"]),
                    str(r["selected_pair"]),
                    None if pd.isna(r["inner_best_sharpe_1_5x"]) else float(r["inner_best_sharpe_1_5x"]),
                    int(r["n_positive_pairs"]),
                )
                for _, r in selection_log.iterrows()
                if str(r["decision_end"]) >= forward_start_date or str(r["decision_start"]) >= forward_start_date
            ]
            if pair_rows:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO pair_selection_log (
                        decision_start, train_through, decision_end, selected_pair,
                        inner_best_sharpe_1_5x, n_positive_pairs
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    pair_rows,
                )

        fwd_ts = pd.Timestamp(forward_start_date)
        fwd_dates = [d for d in weights.index if d >= fwd_ts]
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

        # 1. Persist historical decision snapshots (idempotent on signal_date; never mutates prior snapshots)
        for sig_dt in fwd_dates:
            sig_str = sig_dt.strftime("%Y-%m-%d")
            w_row = weights.loc[sig_dt]
            nonzero = {t: round(float(v), 6) for t, v in w_row.items() if abs(float(v)) > 1e-10}
            gross_t = float(sum(abs(v) for v in nonzero.values()))
            net_t = float(sum(nonzero.values()))
            pair_name = _selected_pair_for_date(selection_log, sig_str)

            buoy_z = None
            stale = None
            news_z = None
            if sig_dt in scores.index:
                sr = scores.loc[sig_dt]
                buoy_z = None if pd.isna(sr["buoy_phys_z"]) else float(sr["buoy_phys_z"])
                stale = None if pd.isna(sr["buoy_staleness_days"]) else int(sr["buoy_staleness_days"])
                news_z = None if pd.isna(sr["news_z"]) else float(sr["news_z"])

            conn.execute(
                """
                INSERT OR IGNORE INTO decision_snapshots (
                    signal_date, strategy_name, run_ts_utc, selected_pair,
                    gross_target, net_target, buoy_phys_z, buoy_staleness_days, news_z, weights_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sig_str,
                    strategy_name,
                    now_utc,
                    pair_name,
                    gross_t,
                    net_t,
                    buoy_z,
                    stale,
                    news_z,
                    json.dumps(nonzero, sort_keys=True),
                ),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO daily_signals (
                    signal_date, run_ts_utc, selected_pair,
                    gross_target, net_target, buoy_phys_z, buoy_staleness_days, news_z, weights_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sig_str,
                    now_utc,
                    pair_name,
                    gross_t,
                    net_t,
                    buoy_z,
                    stale,
                    news_z,
                    json.dumps(nonzero, sort_keys=True),
                ),
            )

        # 2. Settle pending bars strictly on or after forward_start_date at Next-Open (t -> open[t+1] -> open[t+2])
        all_dates = list(opens.index)
        date_to_pos = {d: i for i, d in enumerate(all_dates)}
        tickers = list(weights.columns)

        # Keep chronological order; skip any exec_date already settled (strict idempotency)
        for sig_dt in fwd_dates:
            pos = date_to_pos.get(sig_dt)
            if pos is None or pos + 2 >= len(all_dates):
                continue
            exec_dt = all_dates[pos + 1]
            exit_dt = all_dates[pos + 2]
            exec_str = exec_dt.strftime("%Y-%m-%d")
            sig_str = sig_dt.strftime("%Y-%m-%d")

            if conn.execute("SELECT 1 FROM daily_nav WHERE date = ?", (exec_str,)).fetchone():
                continue

            prev = conn.execute(
                "SELECT date, nav, peak_nav FROM daily_nav WHERE date < ? ORDER BY date DESC LIMIT 1",
                (exec_str,),
            ).fetchone()
            if prev is None:
                prev_weights = {t: 0.0 for t in tickers}
                prev_nav = float(initial_capital)
                prev_peak = float(initial_capital)
            else:
                prev_date_str = str(prev[0])
                prev_nav = float(prev[1])
                prev_peak = float(prev[2])
                # Reconstruct held weights from previous settled signal
                prev_sig = conn.execute(
                    "SELECT weights_json FROM daily_signals WHERE signal_date < ? ORDER BY signal_date DESC LIMIT 1",
                    (sig_str,),
                ).fetchone()
                prev_w_map = json.loads(prev_sig[0]) if prev_sig else {}
                prev_weights = {t: float(prev_w_map.get(t, 0.0)) for t in tickers}

            target_row = weights.loc[sig_dt]
            target = {t: float(target_row[t]) for t in tickers}

            fee_total = 0.0
            for t in tickers:
                delta = target[t] - prev_weights[t]
                if abs(delta) <= 1e-10:
                    continue
                fill_open = float(opens.loc[exec_dt, t])
                bps_val = float(cost_bps.loc[exec_dt, t])
                fee_t = abs(delta) * bps_val / 10_000.0
                fee_total += fee_t
                conn.execute(
                    """
                    INSERT OR IGNORE INTO executions (
                        exec_id, exec_date, signal_date, ticker, prev_weight, new_weight,
                        delta_weight, fill_open_price, fee_bps, fee_ret
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"{exec_str}_{t}",
                        exec_str,
                        sig_str,
                        t,
                        prev_weights[t],
                        target[t],
                        delta,
                        fill_open,
                        bps_val,
                        fee_t,
                    ),
                )

            cal_days = float((exit_dt - exec_dt).days)
            borrow_total = 0.0
            gross_ret = 0.0
            for t in tickers:
                w_t = target[t]
                if abs(w_t) > 1e-10:
                    op_in = float(opens.loc[exec_dt, t])
                    op_out = float(opens.loc[exit_dt, t])
                    gross_ret += w_t * (op_out / op_in - 1.0)
                if w_t < -1e-10:
                    b_bps = float(borrow_bps.loc[exec_dt, t])
                    borrow_total += (-w_t) * b_bps * cal_days / 365.0 / 10_000.0

            total_cost = fee_total + borrow_total
            net_ret = gross_ret - total_cost
            nav = prev_nav * (1.0 + net_ret)
            peak = max(prev_peak, nav)
            dd_pct = (nav / peak) - 1.0

            conn.execute(
                """
                INSERT INTO daily_nav (
                    date, gross_exposure, net_exposure, gross_ret, fee_ret, borrow_ret,
                    total_cost_ret, net_ret, nav, peak_nav, drawdown_pct
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    exec_str,
                    float(sum(abs(v) for v in target.values())),
                    float(sum(target.values())),
                    gross_ret,
                    fee_total,
                    borrow_total,
                    total_cost,
                    net_ret,
                    nav,
                    peak,
                    dd_pct,
                ),
            )
        conn.commit()
    return summarize_shadow_db(db_path, strategy_name, initial_capital)


def summarize_shadow_db(db_path: Path, strategy_name: str, initial_capital: float = 100_000.0) -> dict[str, Any]:
    with sqlite3.connect(db_path) as conn:
        nav_df = pd.read_sql_query("SELECT * FROM daily_nav ORDER BY date ASC", conn)
        exec_df = pd.read_sql_query("SELECT * FROM executions ORDER BY exec_date ASC, ticker ASC", conn)
        sig_df = pd.read_sql_query("SELECT * FROM daily_signals ORDER BY signal_date ASC", conn)
        snap_count = int(conn.execute("SELECT COUNT(*) FROM decision_snapshots").fetchone()[0])

    if nav_df.empty:
        return {
            "strategy": strategy_name,
            "db_path": str(db_path),
            "settled_bars": 0,
            "snapshot_count": snap_count,
            "exec_count": int(len(exec_df)),
            "start_date": None,
            "end_date": None,
            "nav": float(initial_capital),
            "cum_ret_pct": 0.0,
            "sharpe": 0.0,
            "max_dd_pct": 0.0,
            "total_fee_bps": 0.0,
            "total_borrow_bps": 0.0,
            "latest_signal_date": str(sig_df["signal_date"].iloc[-1]) if not sig_df.empty else None,
            "latest_pair": str(sig_df["selected_pair"].iloc[-1]) if not sig_df.empty else None,
        }

    r = nav_df["net_ret"].astype(float)
    sd = float(r.std(ddof=1)) if len(r) > 1 else 0.0
    sr = float(r.mean() / sd * np.sqrt(252.0)) if sd > 1e-12 else 0.0
    latest = nav_df.iloc[-1]
    return {
        "strategy": strategy_name,
        "db_path": str(db_path),
        "settled_bars": int(len(nav_df)),
        "snapshot_count": snap_count,
        "exec_count": int(len(exec_df)),
        "start_date": str(nav_df["date"].iloc[0]),
        "end_date": str(latest["date"]),
        "nav": round(float(latest["nav"]), 2),
        "cum_ret_pct": round((float(latest["nav"]) / float(initial_capital) - 1.0) * 100.0, 2),
        "sharpe": round(sr, 3),
        "max_dd_pct": round(float(nav_df["drawdown_pct"].min()) * 100.0, 2),
        "total_fee_bps": round(float(nav_df["fee_ret"].sum()) * 10_000.0, 2),
        "total_borrow_bps": round(float(nav_df["borrow_ret"].sum()) * 10_000.0, 2),
        "latest_signal_date": str(sig_df["signal_date"].iloc[-1]) if not sig_df.empty else None,
        "latest_pair": str(sig_df["selected_pair"].iloc[-1]) if not sig_df.empty else None,
    }


def compare_shadow_over_identical_dates(
    db_map: dict[str, Path],
    initial_capital: float = 100_000.0,
) -> pd.DataFrame:
    """Compare P4, P6, and V1 over their exact common settled forward trading dates."""
    nav_frames: dict[str, pd.DataFrame] = {}
    exec_counts: dict[str, int] = {}
    for name, path in db_map.items():
        if not path.exists():
            continue
        with sqlite3.connect(path) as conn:
            df = pd.read_sql_query("SELECT * FROM daily_nav ORDER BY date ASC", conn)
            ex_cnt = int(conn.execute("SELECT COUNT(*) FROM executions").fetchone()[0])
        if not df.empty:
            nav_frames[name] = df.set_index("date")
            exec_counts[name] = ex_cnt

    if not nav_frames:
        return pd.DataFrame()

    common_idx = None
    for df in nav_frames.values():
        common_idx = df.index if common_idx is None else common_idx.intersection(df.index)
    common_idx = common_idx.sort_values()

    rows: list[dict[str, Any]] = []
    for name, df in nav_frames.items():
        sub = df.loc[common_idx]
        r = sub["net_ret"].astype(float)
        eq = float(initial_capital) * (1.0 + r).cumprod()
        pk = eq.cummax()
        dd = (eq / pk) - 1.0
        sd = float(r.std(ddof=1)) if len(r) > 1 else 0.0
        sr = float(r.mean() / sd * np.sqrt(252.0)) if sd > 1e-12 else 0.0
        rows.append(
            {
                "strategy": name,
                "common_bars": int(len(sub)),
                "start_date": str(common_idx[0]),
                "end_date": str(common_idx[-1]),
                "rebased_nav": round(float(eq.iloc[-1]), 2),
                "cum_ret_pct": round((float(eq.iloc[-1]) / float(initial_capital) - 1.0) * 100.0, 2),
                "sharpe": round(sr, 3),
                "max_dd_pct": round(float(dd.min()) * 100.0, 2),
                "avg_gross_pct": round(float(sub["gross_exposure"].mean()) * 100.0, 2),
                "fee_bps": round(float(sub["fee_ret"].sum()) * 10_000.0, 2),
                "borrow_bps": round(float(sub["borrow_ret"].sum()) * 10_000.0, 2),
                "executions": exec_counts.get(name, 0),
            }
        )
    return pd.DataFrame(rows)
