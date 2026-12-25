"""Independent daily accounting, settlement, and decision persistence."""

from __future__ import annotations

import json
from decimal import Decimal

import numpy as np
import pandas as pd

from src.event_alpha_v8.etf import ORIGINAL_ETFS
from src.event_alpha_final.account import PaperAccount
from src.event_alpha_final.accounting import (
    CashInterval,
    accounting_identity,
    apply_fill,
    complete_target_weights,
    completed_interest,
    unrealized_pnl,
)
from src.event_alpha_final.config import ACCOUNT_ID
from src.event_alpha_final.data import combined_equity_panel, combined_etf_history, latest_known_rate
from src.event_alpha_final.execution import next_session, utc_now_iso, xnys_calendar
from src.event_alpha_final.ledger import deterministic_id


def _positions(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM positions WHERE account_id=?", (ACCOUNT_ID,)).fetchall()]


def _open_price(ticker, session, panels, etf_opens):
    session = pd.Timestamp(session)
    if ticker in ORIGINAL_ETFS:
        if session not in etf_opens.index or ticker not in etf_opens.columns:
            return np.nan
        return float(etf_opens.loc[session, ticker])
    if ticker not in panels["open"].columns or session not in panels["open"].index:
        return np.nan
    return float(panels["open"].loc[session, ticker])


def created_before_open(created_utc, session):
    created = pd.Timestamp(created_utc)
    if created.tzinfo is None:
        created = created.tz_localize("UTC")
    open_ts = pd.Timestamp(pd.Timestamp(session).date()).tz_localize("America/New_York") + pd.Timedelta(hours=9, minutes=30)
    return created.tz_convert("America/New_York") < open_ts


def load_book(conn, account):
    positions = _positions(conn)
    held = sorted({p["ticker"] for p in positions} | set(ORIGINAL_ETFS))
    costs = {ticker: (5.0 if ticker in ORIGINAL_ETFS else 15.0) for ticker in held}
    shares = []
    avg = {}
    for ticker in held:
        sleeve = "ETF" if ticker in ORIGINAL_ETFS else "EQUITY"
        row = next((p for p in positions if p["ticker"] == ticker and p["sleeve"] == sleeve), None)
        shares.append(0.0 if row is None else float(row["shares"]))
        avg[ticker] = 0.0 if row is None else float(row.get("average_cost") or 0.0)
    book = PaperAccount(held, costs, initial_nav=100000.0, cash=float(account["cash"]), shares=shares)
    return book, held, costs, avg


def persist_positions(conn, book, held, prices, avg, now):
    conn.execute("DELETE FROM positions WHERE account_id=?", (ACCOUNT_ID,))
    for i, ticker in enumerate(held):
        if abs(book.shares[i]) <= 1e-12:
            continue
        sleeve = "ETF" if ticker in ORIGINAL_ETFS else "EQUITY"
        conn.execute(
            """INSERT INTO positions(account_id, ticker, sleeve, shares, cost_basis, last_mark, updated_utc, average_cost)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                ACCOUNT_ID,
                ticker,
                sleeve,
                float(book.shares[i]),
                float(avg.get(ticker, 0.0)),
                float(prices[i]),
                now,
                float(avg.get(ticker, 0.0)),
            ),
        )


def mark_and_accrue(conn, account, session, panels=None, etf_opens=None):
    """Close the previous completed interval at this session open. No new trades."""
    session = str(pd.Timestamp(session).date())
    last = account.get("last_settled_session")
    if not last:
        return {"closed": False, "interest": 0.0}
    existing = conn.execute("SELECT session FROM daily_nav WHERE session=?", (last,)).fetchone()
    interval_id = deterministic_id("interval", last, session)
    already = conn.execute("SELECT interval_id FROM cash_intervals WHERE interval_id=?", (interval_id,)).fetchone()
    if already and existing:
        return {"closed": True, "interest": 0.0, "idempotent": True}
    panels = combined_equity_panel() if panels is None else panels
    etf_opens = combined_etf_history()[0] if etf_opens is None else etf_opens
    book, held, costs, avg = load_book(conn, account)
    prices = [_open_price(ticker, session, panels, etf_opens) for ticker in held]
    for i, ticker in enumerate(held):
        if abs(book.shares[i]) > 1e-12 and (not np.isfinite(prices[i]) or prices[i] <= 0):
            raise RuntimeError(f"Missing opening price for {ticker}")
    rate, rate_date = latest_known_rate(last)
    interval = CashInterval(
        start_session=last,
        end_session=session,
        opening_cash=Decimal(str(book.cash)),
        known_annual_rate=Decimal(str(rate)),
        rate_known_at=rate_date,
    )
    interest = float(completed_interest(interval))
    if already is None:
        conn.execute(
            """INSERT INTO cash_intervals(interval_id, start_session, end_session, opening_cash, known_annual_rate, rate_known_at, interest, recorded_utc)
               VALUES (?,?,?,?,?,?,?,?)""",
            (interval_id, last, session, float(book.cash), float(rate), rate_date, interest, utc_now_iso()),
        )
        conn.execute(
            "INSERT OR IGNORE INTO cash_movements(movement_id, session, kind, amount, recorded_utc) VALUES (?,?,?,?,?)",
            (deterministic_id("interest", last, session), session, "INTEREST", interest, utc_now_iso()),
        )
        book.cash = book.cash + interest
    nav = book.nav(np.asarray(prices, dtype=float))
    equity_value = float(sum(book.shares[i] * prices[i] for i, t in enumerate(held) if t not in ORIGINAL_ETFS))
    etf_value = float(sum(book.shares[i] * prices[i] for i, t in enumerate(held) if t in ORIGINAL_ETFS))
    unreal = float(sum(unrealized_pnl(book.shares[i], avg.get(held[i], 0.0), prices[i]) for i in range(len(held)) if abs(book.shares[i]) > 1e-12))
    realized = float(conn.execute("SELECT COALESCE(SUM(amount),0) FROM cash_movements WHERE kind='REALIZED'").fetchone()[0])
    fees = float(conn.execute("SELECT COALESCE(SUM(fee),0) FROM fills").fetchone()[0])
    interest_total = float(conn.execute("SELECT COALESCE(SUM(interest),0) FROM cash_intervals").fetchone()[0])
    identity = accounting_identity(account["initial_capital"], realized, unreal, interest_total, fees)
    prev = conn.execute("SELECT closing_nav FROM daily_nav WHERE session=?", (last,)).fetchone()
    opening = float(account["initial_capital"]) if prev is None else float(prev["closing_nav"])
    peak_row = conn.execute("SELECT MAX(closing_nav) FROM daily_nav").fetchone()[0]
    peak = max(float(account["initial_capital"]), float(peak_row or account["initial_capital"]), nav)
    if existing is None:
        conn.execute(
            """INSERT INTO daily_nav(session, opening_nav, closing_nav, cash, equity_value, etf_value, interest, fees, realized_pnl, unrealized_pnl, net_return, drawdown)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (last, opening, nav, book.cash, equity_value, etf_value, interest, 0.0, realized, unreal, nav / opening - 1.0, nav / peak - 1.0),
        )
    else:
        stored = conn.execute("SELECT closing_nav, cash FROM daily_nav WHERE session=?", (last,)).fetchone()
        if abs(float(stored["closing_nav"]) - nav) > 0.01 or abs(float(stored["cash"]) - book.cash) > 0.01:
            raise RuntimeError("RECONCILIATION_FAILED")
    conn.execute("UPDATE account SET cash=? WHERE account_id=?", (book.cash, ACCOUNT_ID))
    account["cash"] = book.cash
    persist_positions(conn, book, held, prices, avg, utc_now_iso())
    return {"closed": True, "interest": interest, "nav": nav, "identity": identity}


def settle_session(conn, account, session, panels=None, etf_opens=None):
    session = str(pd.Timestamp(session).date())
    pending = [dict(r) for r in conn.execute("SELECT * FROM orders WHERE status='PENDING' AND execution_session=? ORDER BY ticker", (session,)).fetchall()]
    panels = combined_equity_panel() if panels is None else panels
    etf_opens = combined_etf_history()[0] if etf_opens is None else etf_opens
    if account.get("last_settled_session") and account["last_settled_session"] != session:
        mark_and_accrue(conn, account, session, panels, etf_opens)
        account["cash"] = float(conn.execute("SELECT cash FROM account WHERE account_id=?", (ACCOUNT_ID,)).fetchone()[0])
    if not pending:
        if not account.get("last_settled_session"):
            # First cash-only session after activation: record the open interval start without premature interest.
            conn.execute(
                "UPDATE account SET last_settled_session=? WHERE account_id=?",
                (session, ACCOUNT_ID),
            )
            account["last_settled_session"] = session
        return 0
    if any(not created_before_open(row["created_utc"], session) for row in pending):
        for row in pending:
            if not created_before_open(row["created_utc"], session):
                conn.execute("UPDATE orders SET status=? WHERE order_id=?", ("REJECTED_LATE", row["order_id"]))
        return 0
    book, held, costs, avg = load_book(conn, account)
    extra = [row["ticker"] for row in pending if row["ticker"] not in held]
    if extra:
        held = sorted(set(held) | set(extra))
        costs = {ticker: (5.0 if ticker in ORIGINAL_ETFS else 15.0) for ticker in held}
        shares = []
        positions = {p["ticker"]: p for p in _positions(conn)}
        for ticker in held:
            shares.append(float(positions.get(ticker, {}).get("shares", 0.0)))
            avg.setdefault(ticker, float(positions.get(ticker, {}).get("average_cost") or 0.0))
        book = PaperAccount(held, costs, initial_nav=100000.0, cash=float(account["cash"]), shares=shares)
    prices = [_open_price(ticker, session, panels, etf_opens) for ticker in held]
    desired = {row["ticker"]: float(row["target_weight"] or 0.0) for row in pending}
    existing_pos = {held[i]: float(book.shares[i]) for i in range(len(held)) if abs(book.shares[i]) > 1e-12}
    targets_map = complete_target_weights(existing_pos, desired)
    target = np.array([targets_map.get(ticker, 0.0) for ticker in held], dtype=float)
    for i, ticker in enumerate(held):
        if (abs(book.shares[i]) > 1e-12 or target[i] > 1e-12) and (not np.isfinite(prices[i]) or prices[i] <= 0):
            raise RuntimeError(f"Missing opening price for {ticker}")
    before = book.shares.copy()
    prev_target = None
    last_decision = conn.execute("SELECT target_json FROM decisions ORDER BY generated_utc DESC LIMIT 1").fetchone()
    fees = book.rebalance(pd.Timestamp(session), np.asarray(prices, dtype=float), target, reason="rebalance")
    now = utc_now_iso()
    settled = 0
    realized_total = 0.0
    for i, ticker in enumerate(held):
        delta = float(book.shares[i] - before[i])
        order = next((row for row in pending if row["ticker"] == ticker), None)
        if order is None and abs(delta) > 1e-12:
            order_id = deterministic_id("exit", session, ticker)
            conn.execute(
                """INSERT OR IGNORE INTO orders(order_id, decision_id, ticker, sleeve, side, target_weight, execution_session, status, created_utc, reason)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (order_id, pending[0]["decision_id"], ticker, "ETF" if ticker in ORIGINAL_ETFS else "EQUITY", "EXIT", 0.0, session, "PENDING", pending[0]["created_utc"], "implicit_exit"),
            )
            order = {"order_id": order_id, "ticker": ticker}
        if order is None:
            continue
        existing_fill = conn.execute("SELECT fill_id FROM fills WHERE order_id=?", (order["order_id"],)).fetchone()
        if existing_fill:
            continue
        if abs(delta) <= 1e-12:
            conn.execute("UPDATE orders SET status=? WHERE order_id=?", ("UNCHANGED", order["order_id"]))
            continue
        fill = apply_fill(before[i], avg.get(ticker, 0.0), delta, prices[i])
        avg[ticker] = float(fill["average_cost"])
        realized_total += float(fill["gross_realized_pnl"])
        notional = abs(delta) * float(prices[i])
        fee = notional * costs[ticker] / 10_000.0
        conn.execute(
            """INSERT INTO fills(fill_id, order_id, ticker, execution_session, shares, price, notional, fee, recorded_utc, reason)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (deterministic_id("fill", order["order_id"]), order["order_id"], ticker, session, delta, float(prices[i]), notional, fee, now, "rebalance"),
        )
        conn.execute("UPDATE orders SET status=? WHERE order_id=?", ("FILLED", order["order_id"]))
        settled += 1
    if abs(realized_total) > 0:
        conn.execute(
            "INSERT OR IGNORE INTO cash_movements(movement_id, session, kind, amount, recorded_utc) VALUES (?,?,?,?,?)",
            (deterministic_id("realized", session), session, "REALIZED", realized_total, now),
        )
    persist_positions(conn, book, held, prices, avg, now)
    conn.execute(
        "UPDATE account SET cash=?, last_settled_session=?, status=? WHERE account_id=?",
        (book.cash, session, "FORWARD_PAPER_ACTIVE", ACCOUNT_ID),
    )
    account["cash"] = book.cash
    account["last_settled_session"] = session
    return settled


def process_completed_sessions(conn, account, available_sessions):
    """Value every completed interval whose ending open is known. Does not invent trades."""
    settled = 0
    for session in available_sessions:
        session = str(pd.Timestamp(session).date())
        pending = conn.execute(
            "SELECT COUNT(*) FROM orders WHERE status='PENDING' AND execution_session=?",
            (session,),
        ).fetchone()[0]
        last = account.get("last_settled_session")
        if last and pd.Timestamp(session) <= pd.Timestamp(last) and pending == 0:
            continue
        if pending or not last or pd.Timestamp(session) > pd.Timestamp(last or "1900-01-01"):
            # Only settle when the session open is available. Caller filters available_sessions.
            if pending:
                settled += settle_session(conn, account, session)
            elif last and pd.Timestamp(session) > pd.Timestamp(last):
                mark_and_accrue(conn, account, session)
                conn.execute("UPDATE account SET last_settled_session=? WHERE account_id=?", (session, ACCOUNT_ID))
                account["last_settled_session"] = session
            elif not last:
                settle_session(conn, account, session)
    return settled
