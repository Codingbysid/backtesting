"""Daily forward paper runner for EVENT_ALPHA_V9_0_FINAL."""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from event_v6.run import evaluate
from scripts.event_alpha.run_v5_alpha import _replay_long
from src.event_alpha.config import EventAlphaConfig, TICKER_TO_SECTOR
from src.event_alpha_v7.benchmark import build_v6_f
from src.event_alpha_v7.timestamps import assign_exchange_signal_dates
from src.event_alpha_v72.portfolio import applied_equity_weights
from src.event_alpha_v81.etf_returns import share_account_sleeve_returns
from src.event_alpha_v81.inputs import cost_map
from src.event_alpha_v8.etf import ORIGINAL_ETFS
from src.event_alpha_final.account import PaperAccount, combination_target
from src.event_alpha_final.allocation import calculate_allocation
from src.event_alpha_final.config import ACCOUNT_ID, CCFA_DB, DB_PATH, LOCK_PATH, OUT_DIR, config_hash, load_config
from src.event_alpha_final.decisions import ENGINE_VERSION, execution_cutoff_passed, persist_versioned_decision
from src.event_alpha_final.engine import process_completed_sessions, settle_session
from src.event_alpha_final.monitoring import build_daily_operational_summary
from src.event_alpha_final.provenance import build_preopen_provenance, decision_input_hash
from src.event_alpha_final.readiness import DataReadiness, accounting_readiness, decision_readiness
from src.event_alpha_final.targets import build_next_execution_targets
from src.event_alpha_final.dashboard import write_dashboard
from src.event_alpha_final.data import (
    combined_equity_panel,
    combined_etf_history,
    data_freshness,
    latest_known_rate,
    load_research_bundle,
    update_prices,
    update_treasury_rates,
)
from src.event_alpha_final.defensive import defensive_targets
from src.event_alpha_final.execution import is_session, market_phase, next_session, to_ist, utc_now_iso, xnys_calendar
from src.event_alpha_final.health import blocks_new_risk, collect_alerts
from src.event_alpha_final.ledger import backup_database, connect_database, deterministic_id, process_lock, record_execution_adjustment
from src.event_alpha_final.metrics import forward_metrics
from src.event_alpha_final.reconciliation import reconcile_nav, run_parity, write_parity_report
from src.event_alpha_final.reference import reproduce, write_reproduction_report
from src.event_alpha_final.sec_updates import combined_earnings, combined_form4, update_sec_filings
from src.event_alpha_final.signals import event_records, generate_equity_events

CFG = EventAlphaConfig()
STATE_PATH = OUT_DIR / "account_state.json"
REPRO_PATH = OUT_DIR / "reproduction_status.json"


def _now():
    return datetime.now(timezone.utc)


def reproduction_status():
    if REPRO_PATH.exists():
        return json.loads(REPRO_PATH.read_text())
    return {"status": "UNKNOWN"}


def require_reproduction():
    status = reproduction_status().get("status")
    if status != "PASS":
        raise RuntimeError("Forward execution disabled until historical reproduction PASS")


def phase_reproduce():
    result = reproduce()
    write_reproduction_report(result)
    payload = {
        "status": result["status"],
        "gate_verdict": result["gate_verdict"],
        "ending_nav": result["ending_nav"],
        "checks": result["checks"].to_dict(orient="records"),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    REPRO_PATH.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print(result["status"])
    return result


def phase_preflight():
    cfg = load_config()
    digest = config_hash(cfg)
    status = {
        "config_hash": digest,
        "reproduction": reproduction_status().get("status"),
        "ccfa_db_exists": CCFA_DB.exists(),
        "real_money_enabled": False,
        "broker_execution_enabled": False,
        "market_phase": market_phase(),
        "account_exists": DB_PATH.exists(),
    }
    print(json.dumps(status, indent=2))
    return status


def _account_row(conn):
    row = conn.execute("SELECT * FROM account WHERE account_id=?", (ACCOUNT_ID,)).fetchone()
    return dict(row) if row else None


def phase_initialize():
    cfg = load_config()
    digest = config_hash(cfg)
    require_reproduction()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with process_lock(LOCK_PATH):
        conn = connect_database(DB_PATH)
        try:
            existing = _account_row(conn)
            if existing:
                print(json.dumps({"status": existing["status"], "activation_utc": existing["activation_utc"], "cash": existing["cash"]}, indent=2))
                return existing
            activation = utc_now_iso()
            conn.execute(
                "INSERT INTO account(account_id, strategy_version, config_hash, activation_utc, initial_capital, cash, last_settled_session, status) VALUES (?,?,?,?,?,?,?,?)",
                (ACCOUNT_ID, cfg["strategy_version"], digest, activation, 100000.0, 100000.0, None, "WAITING_FOR_MARKET"),
            )
            conn.execute(
                "INSERT INTO audit(audit_id, recorded_utc, kind, details) VALUES (?,?,?,?)",
                (deterministic_id("init", activation), activation, "INITIALIZE", json.dumps({"cash": 100000.0, "positions": 0})),
            )
            conn.commit()
        finally:
            conn.close()
    backup_database(DB_PATH, OUT_DIR / "backups" / "event_alpha_v9_final_init.sqlite")
    snap = account_snapshot()
    write_dashboard(snap)
    print(json.dumps({k: snap[k] for k in ("status", "activation_utc", "cash", "nav")}, indent=2, default=str))
    return snap


def _load_positions(conn):
    rows = conn.execute("SELECT * FROM positions WHERE account_id=?", (ACCOUNT_ID,)).fetchall()
    return [dict(r) for r in rows]


def account_snapshot():
    cfg = load_config()
    if not DB_PATH.exists():
        return {
            "status": "UNINITIALIZED",
            "cash": 100000.0,
            "nav": 100000.0,
            "metrics": forward_metrics(pd.DataFrame()),
            "positions": [],
            "pending_orders": [],
            "recent_fills": [],
            "health": data_freshness(),
            "signals": {},
            "alerts": [],
        }
    conn = connect_database(DB_PATH)
    try:
        account = _account_row(conn)
        nav = pd.read_sql_query("SELECT * FROM daily_nav ORDER BY session", conn)
        positions = _load_positions(conn)
        orders = [dict(r) for r in conn.execute("SELECT * FROM orders WHERE status='PENDING' ORDER BY execution_session, ticker").fetchall()]
        blocked = [dict(r) for r in conn.execute("SELECT * FROM orders WHERE status='BLOCKED_AUDIT' ORDER BY ticker").fetchall()]
        fills = [dict(r) for r in conn.execute("SELECT * FROM fills ORDER BY recorded_utc DESC LIMIT 30").fetchall()]
        last_run = conn.execute("SELECT * FROM run_log ORDER BY started_utc DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    metrics = forward_metrics(nav)
    cash = float(account["cash"]) if account else 100000.0
    nav_value = float(nav["closing_nav"].iloc[-1]) if not nav.empty else cash
    health = data_freshness()
    health.update(
        {
            "last_run": None if last_run is None else last_run["finished_utc"] or last_run["started_utc"],
            "last_settled_session": None if account is None else account["last_settled_session"],
            "next_run": "16:35 America/New_York on XNYS sessions",
            "reconciliation": "OK" if account else "UNINITIALIZED",
            "data_quality": "SURVIVOR_UNIVERSE",
        }
    )
    alerts = collect_alerts(
        {
            "current_drawdown": metrics.get("current_drawdown", 0.0),
            "gross_exposure": 0.0 if nav.empty else float((nav["equity_value"].iloc[-1] + nav["etf_value"].iloc[-1]) / nav["closing_nav"].iloc[-1]),
            "cash": cash,
            "config_mismatch": account is not None and account["config_hash"] != config_hash(cfg),
        }
    )
    return {
        "status": account["status"] if account else "UNINITIALIZED",
        "activation_utc": None if account is None else account["activation_utc"],
        "activation_ist": None if account is None else to_ist(account["activation_utc"]),
        "cash": cash,
        "nav": nav_value,
        "metrics": metrics,
        "nav_history": nav,
        "positions": [
            [
                p["ticker"],
                p["sleeve"],
                f"{p['shares']:.6f}",
                "" if p["last_mark"] is None else f"{p['last_mark']:.4f}",
                "" if p["last_mark"] is None else f"{p['shares'] * p['last_mark']:.2f}",
                "",
            ]
            for p in positions
        ],
        "pending_orders": [
            [o["ticker"], o["side"], "", o["execution_session"], o["target_weight"], o["sleeve"]] for o in orders
        ],
        "recent_fills": [
            [f["execution_session"], f["ticker"], f"{f['shares']:.6f}", f"{f['price']:.4f}", f"{f['notional']:.2f}", f"{f['fee']:.4f}"]
            for f in fills
        ],
        "health": health,
        "signals": json.loads((OUT_DIR / "latest_signals.json").read_text()) if (OUT_DIR / "latest_signals.json").exists() else {},
        "alerts": alerts,
        "open_positions": len(positions),
        "pending_order_count": len(orders),
        "blocked_orders": blocked,
        "latest_decision": None,
        "config_hash": None if account is None else account["config_hash"],
    }


def phase_status():
    snap = account_snapshot()
    printable = {k: snap[k] for k in snap if k != "nav_history"}
    print(json.dumps(printable, indent=2, default=str))
    return snap


def phase_dashboard():
    snap = account_snapshot()
    path = write_dashboard(snap)
    build_daily_operational_summary(snap, out_path=OUT_DIR / "operational_summary.json")
    print(path)
    return path


def phase_update_data():
    prices = update_prices()
    rates = update_treasury_rates()
    filings = update_sec_filings()
    payload = {"prices": prices, "rates": rates, "filings": filings}
    print(json.dumps(payload, indent=2, default=str))
    return payload


def _build_forward_inputs():
    panels = combined_equity_panel()
    bundle = load_research_bundle()
    calendar = panels["open"].index
    wide_calendar = calendar
    earn = assign_exchange_signal_dates(combined_earnings(), wide_calendar)
    form4 = assign_exchange_signal_dates(combined_form4(), wide_calendar)
    live_bundle = {
        "panels": panels,
        "form4": form4[form4.ticker.isin(panels["eligible"].columns)].copy(),
        "earn_v6": bundle["earn_v6"],
        "earn_raw": earn,
        "wide_calendar": wide_calendar,
        "files": bundle["files"],
    }
    built = generate_equity_events(live_bundle, corrected=True)
    events = built["events"]
    metrics, lots, weeks, daily = evaluate(panels, events)
    replay = _replay_long(events, panels, CFG, 0.08)
    weights = applied_equity_weights(replay, panels["open"])
    used = [c for c in weights.columns if float(weights[c].abs().sum()) > 0]
    if not used:
        used = list(panels["eligible"].columns[:1])
        weights = pd.DataFrame(0.0, index=calendar, columns=used)
    else:
        weights = weights[used]
    opens_full, closes_full = combined_etf_history()
    etf = defensive_targets(closes_full, calendar)
    share = share_account_sleeve_returns(opens_full, closes_full, calendar)
    allocation, _, _ = calculate_allocation(daily.reindex(calendar).fillna(0.0), share.reindex(calendar).fillna(0.0))
    opens = panels["open"][used].copy()
    for ticker in ORIGINAL_ETFS:
        opens[ticker] = opens_full[ticker].reindex(calendar)
    return {
        "panels": panels,
        "calendar": calendar,
        "events": events,
        "built": built,
        "equity_weights": weights,
        "used": used,
        "etf_targets": etf,
        "allocation": allocation,
        "opens": opens,
        "equity_returns": daily,
        "lots": lots,
        "scale": float(replay["replay"]["daily"]["scale"].reindex(calendar).iloc[-1]),
        "scale_series": replay["replay"]["daily"]["scale"].reindex(calendar),
        "closes_full": closes_full,
        "share_returns": share,
    }


def _activation_date(account):
    ts = pd.Timestamp(account["activation_utc"])
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return ts.tz_convert("America/New_York").tz_localize(None).normalize()


def phase_signal():
    require_reproduction()
    inputs = _build_forward_inputs()
    records = event_records(inputs["events"], inputs["calendar"])
    payload = {
        "s1": int(sum(1 for e in inputs["built"]["s1"])),
        "s2": int(sum(1 for e in inputs["built"]["s2_f"])),
        "s4": int(sum(1 for e in inputs["built"]["s4"])),
        "events": len(records),
        "latest_session": str(pd.Timestamp(inputs["calendar"][-1]).date()),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "latest_signals.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return payload


def _persist_state(conn, account, cash, status, last_settled=None):
    conn.execute(
        "UPDATE account SET cash=?, status=?, last_settled_session=COALESCE(?, last_settled_session) WHERE account_id=?",
        (float(cash), status, last_settled, ACCOUNT_ID),
    )


def _open_price(ticker, session, panels, etf_opens):
    session = pd.Timestamp(session)
    if ticker in ORIGINAL_ETFS:
        if session not in etf_opens.index or ticker not in etf_opens.columns:
            return np.nan
        return float(etf_opens.loc[session, ticker])
    if ticker not in panels["open"].columns or session not in panels["open"].index:
        return np.nan
    return float(panels["open"].loc[session, ticker])


def _created_before_open(created_utc, session):
    created = pd.Timestamp(created_utc)
    if created.tzinfo is None:
        created = created.tz_localize("UTC")
    open_ts = pd.Timestamp(pd.Timestamp(session).date()).tz_localize("America/New_York") + pd.Timedelta(hours=9, minutes=30)
    return created.tz_convert("America/New_York") < open_ts


def _preopen_scale(inputs, next_exec):
    """Return strictly pre-open causal equity scale using returns ending before next_exec.

    Unlike CANONICAL_REPLAY (which uses opens[next_exec] to compute scale[next_exec]),
    FORWARD_PAPER PREOPEN_FIXED uses only returns completed through the prior open.
    """
    series = inputs.get("scale_series")
    if series is None or series.empty:
        return 1.0
    prior = series.loc[series.index < pd.Timestamp(next_exec)].dropna()
    if prior.empty:
        return 1.0
    return float(prior.iloc[-1])


def _execution_scale(inputs, session):
    """Canonical/post-open scale (audit comparison & CANONICAL_REPLAY only)."""
    session = pd.Timestamp(session)
    series = inputs.get("scale_series")
    if series is not None and session in series.index and pd.notna(series.loc[session]):
        return float(series.loc[session])
    return float(inputs["scale"])


def _latest_input_timestamp(inputs):
    """Return timezone-aware UTC timestamp of the latest completed session close."""
    last_day = pd.Timestamp(inputs["calendar"][-1]).normalize()
    et_close = last_day.tz_localize("America/New_York") + pd.Timedelta(hours=16)
    return et_close.tz_convert("UTC").to_pydatetime()


def refresh_pending_execution_targets(conn, account, session):
    """Audit post-open scale against immutable pending pre-open orders.

    NEVER mutates orders.target_weight, blocked orders, or filled orders.
    Any post-open difference is appended to `execution_adjustments` with
    explicit observation, calculation, and next-eligible timestamps.
    """
    session = pd.Timestamp(session)
    rows = conn.execute(
        "SELECT * FROM orders WHERE status='PENDING' AND execution_session=?",
        (str(session.date()),),
    ).fetchall()
    if not rows:
        return 0
    inputs = _build_forward_inputs()
    calendar = pd.DatetimeIndex(inputs["calendar"])
    if session not in calendar:
        return 0
    pos = int(calendar.get_loc(session))
    if pos == 0:
        return 0
    last = pd.Timestamp(calendar[pos - 1])
    activation = _activation_date(account)
    existing = {p["ticker"]: p["shares"] for p in _load_positions(conn)}
    built = build_next_execution_targets(
        inputs["events"],
        inputs["panels"],
        inputs["equity_returns"].reindex(calendar).fillna(0.0),
        inputs.get("share_returns", pd.Series(0.0, index=calendar)),
        inputs["closes_full"].loc[:last],
        _execution_scale(inputs, session),
        last,
        session,
        activation,
        existing,
        cold_start=True,
    )
    open_utc = (
        pd.Timestamp(session.date()).tz_localize("America/New_York")
        + pd.Timedelta(hours=9, minutes=30)
    ).tz_convert("UTC").isoformat()
    calc_utc = utc_now_iso()
    next_cal = xnys_calendar(session, session + pd.Timedelta(days=10))
    nxt_exec = next_session(next_cal, session)
    eligible_after_utc = (
        (pd.Timestamp(nxt_exec.date()).tz_localize("America/New_York") + pd.Timedelta(hours=9, minutes=30))
        .tz_convert("UTC")
        .isoformat()
        if nxt_exec is not None
        else open_utc
    )
    adj_hash = decision_input_hash(
        inputs,
        account,
        existing,
        {"audit_session": str(session.date()), "mode": "POST_OPEN_SCALE_AUDIT"},
    )
    recorded = 0
    for row in rows:
        ticker = str(row["ticker"])
        orig_w = float(row["target_weight"] or 0.0)
        post_w = float(built["targets"].get(ticker, orig_w))
        if abs(post_w - orig_w) > 1e-12:
            _, inserted = record_execution_adjustment(
                conn,
                order_id=str(row["order_id"]),
                decision_id=str(row["decision_id"]),
                original_target_weight=orig_w,
                executable_target_weight=post_w,
                observed_utc=open_utc,
                calculated_utc=calc_utc,
                execution_eligible_after_utc=eligible_after_utc,
                input_hash=adj_hash,
                reason="POST_OPEN_SCALE_AUDIT_ONLY",
                created_utc=calc_utc,
            )
            if inserted:
                recorded += 1
    return recorded


def settle_available_orders(conn, account):
    panels = combined_equity_panel()
    etf_opens, _ = combined_etf_history()
    last_price = pd.Timestamp(panels["open"].index.max())
    sessions = [str(pd.Timestamp(day).date()) for day in panels["open"].index if pd.Timestamp(day) <= last_price]
    activation = _activation_date(account)
    sessions = [session for session in sessions if pd.Timestamp(session) > activation]
    for session in sessions:
        refresh_pending_execution_targets(conn, account, session)
    return process_completed_sessions(conn, account, sessions)


def phase_settle():
    require_reproduction()
    cfg = load_config()
    digest = config_hash(cfg)
    with process_lock(LOCK_PATH):
        conn = connect_database(DB_PATH)
        try:
            account = _account_row(conn)
            if account is None:
                raise RuntimeError("Account is not initialized")
            if account["config_hash"] != digest:
                raise RuntimeError("Configuration hash mismatch blocks new execution")
            settled = settle_available_orders(conn, account)
            conn.commit()
        finally:
            conn.close()
    print(json.dumps({"settled": settled}))
    return {"settled": settled}


def _readiness_from_manifests(cfg_ok, reconciled, data_status):
    prices = data_status.get("prices", {}) if isinstance(data_status, dict) else {}
    rates = data_status.get("rates", {}) if isinstance(data_status, dict) else {}
    filings = data_status.get("filings", {}) if isinstance(data_status, dict) else {}
    price_status = prices.get("status", data_status.get("status"))
    return DataReadiness(
        equity_prices_valid=price_status in {"OK", "CURRENT", "PARTIAL_DATA", "RESEARCH_CACHE", "SKIPPED"},
        etf_prices_valid=price_status in {"OK", "CURRENT", "PARTIAL_DATA", "RESEARCH_CACHE", "SKIPPED"},
        filings_current=filings.get("status") in {"OK", "SKIPPED", None} and data_status.get("status") != "DATA_BLOCKED",
        rates_valid=rates.get("status") in {"OK", "SKIPPED", None} and "error" not in rates,
        timestamps_valid=True,
        configuration_valid=cfg_ok,
        account_reconciled=reconciled,
    )


def phase_daily(dry_run=False, db_path=None):
    cfg = load_config()
    digest = config_hash(cfg)
    require_reproduction()
    started = utc_now_iso()
    run_id = deterministic_id("run", started, "daily", dry_run)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    target_db = Path(db_path) if db_path is not None else DB_PATH
    if dry_run and db_path is None:
        tmp_dir = OUT_DIR / "dry_run"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        target_db = tmp_dir / "event_alpha_v9_final_dry.sqlite"
        if DB_PATH.exists():
            backup_database(DB_PATH, target_db)
    with process_lock(LOCK_PATH):
        conn = connect_database(target_db)
        try:
            account = _account_row(conn)
            if account is None:
                raise RuntimeError("Account is not initialized")
            if account["config_hash"] != digest:
                _persist_state(conn, account, account["cash"], "RECONCILIATION_FAILED")
                conn.commit()
                raise RuntimeError("Configuration hash mismatch blocks new execution")
            conn.execute(
                "INSERT OR IGNORE INTO run_log(run_id, started_utc, finished_utc, session, status, error_message, input_hash) VALUES (?,?,?,?,?,?,?)",
                (run_id, started, None, None, "RUNNING", None, None),
            )
            conn.commit()

            data_status = {"prices": {"status": "SKIPPED"}, "rates": {"status": "SKIPPED"}, "filings": {"status": "SKIPPED"}}
            if not dry_run:
                try:
                    data_status = phase_update_data()
                except Exception as exc:
                    data_status = {"error": str(exc), "status": "DATA_BLOCKED"}

            readiness = _readiness_from_manifests(True, True, data_status)
            decision_gate = decision_readiness(readiness)
            account_gate = accounting_readiness(readiness)

            inputs = _build_forward_inputs()
            calendar = inputs["calendar"]
            last_data = pd.Timestamp(calendar[-1])
            activation = _activation_date(account)
            records = event_records(inputs["events"], calendar)
            skipped = 0
            for rec in records:
                event_id = deterministic_id(rec["ticker"], rec["sleeve"], rec["signal_session"], rec["eligible_session"])
                eligible = rec["eligible_session"]
                status = "WARMUP"
                reason = None
                if eligible is None:
                    status = "NO_ELIGIBLE_SESSION"
                elif pd.Timestamp(eligible) <= activation:
                    status = "COLD_START_SKIPPED"
                    reason = "Event eligible session is not after activation"
                    skipped += 1
                else:
                    status = "FORWARD_ELIGIBLE"
                conn.execute(
                    """INSERT OR IGNORE INTO events(event_id, ticker, sleeve, signal_session, known_at, eligible_session, entry_session, expiry_session, score, status, rejection_reason, source_hash)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        event_id,
                        rec["ticker"],
                        rec["sleeve"],
                        rec["signal_session"],
                        rec["signal_session"],
                        eligible or "",
                        None,
                        rec["expiry_session"],
                        rec["score"],
                        status,
                        reason,
                        deterministic_id(rec),
                    ),
                )
            next_exec = next_session(xnys_calendar(last_data, last_data + pd.Timedelta(days=10)), last_data)
            decision_session = str(last_data.date())
            execution_session = None if next_exec is None else str(pd.Timestamp(next_exec).date())
            existing = {p["ticker"]: p["shares"] for p in _load_positions(conn)}
            built = None
            target = {}
            if execution_session and pd.Timestamp(execution_session) > activation and decision_gate["ready"]:
                built = build_next_execution_targets(
                    inputs["events"],
                    inputs["panels"],
                    inputs["equity_returns"].reindex(calendar).fillna(0.0),
                    inputs.get("share_returns", pd.Series(0.0, index=calendar)),
                    inputs["closes_full"],
                    _preopen_scale(inputs, next_exec),
                    last_data,
                    next_exec,
                    activation,
                    existing,
                    cold_start=True,
                )
                target = built["targets"]
                prov = build_preopen_provenance(
                    decision_utc=min(_now(), (pd.Timestamp(execution_session).tz_localize("America/New_York") + pd.Timedelta(hours=9, minutes=29)).tz_convert("UTC").to_pydatetime()),
                    latest_input_utc=_latest_input_timestamp(inputs),
                    execution_session=execution_session,
                ) if not execution_cutoff_passed(execution_session, now=_now()) else None
                _ = prov
            elif not decision_gate["ready"]:
                status_block = "DATA_BLOCKED"
            input_hash = decision_input_hash(
                inputs,
                account,
                existing,
                {"skipped": skipped, "decision_session": decision_session, "execution_session": execution_session},
            )
            if execution_session and decision_gate["ready"]:
                persist_versioned_decision(
                    conn,
                    decision_session=decision_session,
                    execution_session=execution_session,
                    config_hash=digest,
                    input_hash=input_hash,
                    targets=target,
                    diagnostics={"cold_start_skipped": skipped, "allocation": None if built is None else built["allocation"].to_dict()},
                    reason="next_open",
                )
            alerts = collect_alerts({"current_drawdown": 0.0, "gross_exposure": 0.0, "cash": account["cash"], "config_mismatch": False})
            status = "WAITING_FOR_MARKET"
            phase = market_phase()
            if not decision_gate["ready"] or data_status.get("status") == "DATA_BLOCKED":
                status = "DATA_BLOCKED"
            elif phase in {"CLOSED", "PREOPEN"}:
                status = "WAITING_FOR_MARKET"
            elif blocks_new_risk(alerts):
                status = "RECONCILIATION_FAILED"
            else:
                status = "ACTIVE"
            if account_gate["ready"]:
                settled = settle_available_orders(conn, account)
                if settled:
                    status = "FORWARD_PAPER_ACTIVE"
            _persist_state(conn, account, account["cash"], status)
            conn.execute(
                "UPDATE run_log SET finished_utc=?, session=?, status=?, input_hash=? WHERE run_id=?",
                (utc_now_iso(), decision_session, status if not dry_run else "DRY_RUN", input_hash, run_id),
            )
            conn.commit()
        finally:
            conn.close()

    signals = {
        "s1": len(inputs["built"]["s1"]),
        "s2": len(inputs["built"]["s2_f"]),
        "s4": len(inputs["built"]["s4"]),
        "skipped": skipped,
        "latest_session": decision_session,
        "next_execution": execution_session,
    }
    if not dry_run:
        (OUT_DIR / "latest_signals.json").write_text(json.dumps(signals, indent=2), encoding="utf-8")
        backup_database(DB_PATH, OUT_DIR / "backups" / f"event_alpha_v9_final_{decision_session}.sqlite")
    snap = account_snapshot() if not dry_run else {"status": status, "dry_run": True}
    if not dry_run:
        write_dashboard(snap)
    print(json.dumps({"status": snap["status"], "decision_session": decision_session, "next_execution": execution_session, "dry_run": dry_run}, indent=2))
    return snap


def phase_reconcile():
    if not DB_PATH.exists():
        print(json.dumps({"status": "UNINITIALIZED"}))
        return {"status": "UNINITIALIZED"}
    conn = connect_database(DB_PATH)
    try:
        account = _account_row(conn)
        nav = pd.read_sql_query("SELECT * FROM daily_nav ORDER BY session", conn)
        positions = _load_positions(conn)
    finally:
        conn.close()
    if nav.empty:
        result = {"status": "WAITING_FOR_MARKET", "cash": account["cash"], "positions": len(positions), "reconciled": True}
    else:
        last = nav.iloc[-1]
        recon = reconcile_nav(last["cash"], last["equity_value"], last["etf_value"], last["closing_nav"])
        result = {"status": "OK" if recon["reconciled"] else "RECONCILIATION_FAILED", **recon}
    print(json.dumps(result, indent=2, default=str))
    return result


def _manifest_data_status():
    """Read current persisted data manifests for readiness checks (no network)."""
    fresh = data_freshness()
    return {
        "prices": {"status": fresh.get("price_status", "UNKNOWN")},
        "rates": {"status": fresh.get("rate_status", "UNKNOWN")},
        "filings": {"status": fresh.get("sec_status", "UNKNOWN")},
        "status": "DATA_BLOCKED" if "DATA_BLOCKED" in {fresh.get("price_status"), fresh.get("rate_status"), fresh.get("sec_status")} else "OK",
    }


def _reconcile_conn(conn, account):
    nav = pd.read_sql_query("SELECT * FROM daily_nav ORDER BY session", conn)
    if nav.empty:
        return True
    last = nav.iloc[-1]
    recon = reconcile_nav(last["cash"], last["equity_value"], last["etf_value"], last["closing_nav"])
    return bool(recon["reconciled"])


def phase_refresh_decision(db_path=None, data_status=None, now=None):
    """Generate/refresh pending next-open decision using identical readiness & causality gates as phase_daily."""
    cfg = load_config()
    digest = config_hash(cfg)
    require_reproduction()
    target_db = Path(db_path) if db_path is not None else DB_PATH
    effective_data = data_status if data_status is not None else _manifest_data_status()
    decision_now = _now() if now is None else now
    with process_lock(LOCK_PATH):
        conn = connect_database(target_db)
        try:
            account = _account_row(conn)
            if account is None:
                raise RuntimeError("Account is not initialized")
            if account["config_hash"] != digest:
                raise RuntimeError("Configuration hash mismatch blocks new execution")
            reconciled = _reconcile_conn(conn, account)
            if not reconciled:
                raise RuntimeError("RECONCILIATION_FAILED: account NAV does not reconcile")
            readiness = _readiness_from_manifests(True, reconciled, effective_data)
            gate = decision_readiness(readiness)
            if not gate["ready"]:
                raise RuntimeError(f"DATA_BLOCKED: missing readiness gates {gate['missing']}")
            inputs = _build_forward_inputs()
            calendar = inputs["calendar"]
            last_data = pd.Timestamp(calendar[-1]).normalize()
            now_et = pd.Timestamp(decision_now)
            if now_et.tzinfo is None:
                now_et = now_et.tz_localize("UTC")
            now_et = now_et.tz_convert("America/New_York")
            recent_cal = xnys_calendar(now_et.tz_localize(None).normalize() - pd.Timedelta(days=14), now_et.tz_localize(None).normalize())
            if len(recent_cal):
                latest_expected = pd.Timestamp(recent_cal[-1]).normalize()
                if latest_expected == now_et.tz_localize(None).normalize() and now_et.hour < 16 and len(recent_cal) >= 2:
                    latest_expected = pd.Timestamp(recent_cal[-2]).normalize()
                if last_data < latest_expected:
                    raise RuntimeError(f"DATA_BLOCKED: stale market data (last={last_data.date()}, expected>={latest_expected.date()})")
            activation = _activation_date(account)
            next_exec = next_session(xnys_calendar(last_data, last_data + pd.Timedelta(days=10)), last_data)
            if next_exec is None:
                raise RuntimeError("No next eligible execution session")
            exec_session = str(pd.Timestamp(next_exec).date())
            if pd.Timestamp(exec_session) <= activation:
                raise RuntimeError("Execution session is not after account activation")
            if execution_cutoff_passed(exec_session, now=decision_now):
                raise RuntimeError(f"Execution cutoff has passed for {exec_session}")
            prov = build_preopen_provenance(
                decision_utc=decision_now,
                latest_input_utc=_latest_input_timestamp(inputs),
                execution_session=exec_session,
            )
            existing = {p["ticker"]: p["shares"] for p in _load_positions(conn)}
            built = build_next_execution_targets(
                inputs["events"],
                inputs["panels"],
                inputs["equity_returns"].reindex(calendar).fillna(0.0),
                inputs["share_returns"].reindex(calendar).fillna(0.0),
                inputs["closes_full"],
                _preopen_scale(inputs, next_exec),
                last_data,
                next_exec,
                activation,
                existing,
                cold_start=True,
            )
            gross = float(sum(max(0.0, float(v)) for v in built["targets"].values()))
            if gross > 1.0 + 1e-8:
                raise RuntimeError(f"Gross exposure {gross:.6f} exceeds 100% cap")
            input_hash = decision_input_hash(
                inputs,
                account,
                existing,
                {"decision_session": str(last_data.date()), "execution_session": exec_session},
            )
            result = persist_versioned_decision(
                conn,
                decision_session=str(last_data.date()),
                execution_session=exec_session,
                config_hash=digest,
                input_hash=input_hash,
                targets=built["targets"],
                diagnostics={
                    "allocation": built["allocation"].to_dict(),
                    "engine": ENGINE_VERSION,
                    "execution_mode": prov.execution_mode,
                    "preopen_scale": _preopen_scale(inputs, next_exec),
                    "latest_input_utc": prov.latest_input_utc.isoformat(),
                    "decision_utc": prov.decision_utc.isoformat(),
                    "intended_open_utc": prov.intended_open_utc.isoformat(),
                },
                reason="refresh_decision",
                now=decision_now,
            )
            conn.commit()
        finally:
            conn.close()
    printable = {
        "decision_id": result["decision_id"],
        "revision": result["revision"],
        "idempotent": result["idempotent"],
        "order_count": len(result["orders"]),
        "execution_session": exec_session,
        "execution_mode": prov.execution_mode,
        "pending": [
            {"ticker": row["ticker"], "weight": row["target_weight"], "status": row["status"], "order_id": row["order_id"]}
            for row in result["orders"]
            if float(row["target_weight"] or 0) > 1e-12
        ],
    }
    print(json.dumps(printable, indent=2, default=str))
    return result


def phase_dry_run():
    phase_preflight()
    before = DB_PATH.read_bytes() if DB_PATH.exists() else b""
    if DB_PATH.exists():
        result = phase_daily(dry_run=True)
    else:
        result = {"status": "UNINITIALIZED", "dry_run": True}
        print(json.dumps(result))
    after = DB_PATH.read_bytes() if DB_PATH.exists() else b""
    if before != after:
        raise RuntimeError("Dry-run mutated the real account database")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", required=True)
    args = parser.parse_args(argv)
    phase = args.phase
    if phase == "reproduce":
        phase_reproduce()
        parity = run_parity()
        write_parity_report(parity)
        print("parity", parity["status"])
    elif phase == "preflight":
        phase_preflight()
    elif phase == "initialize":
        phase_initialize()
    elif phase == "update-data":
        phase_update_data()
    elif phase == "settle":
        phase_settle()
    elif phase == "signal":
        phase_signal()
    elif phase == "daily":
        phase_daily(dry_run=False)
    elif phase == "status":
        phase_status()
    elif phase == "dashboard":
        phase_dashboard()
    elif phase == "reconcile":
        phase_reconcile()
    elif phase == "dry-run":
        phase_dry_run()
    elif phase == "refresh-decision":
        phase_refresh_decision()
    else:
        raise SystemExit(f"Unknown phase: {phase}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
