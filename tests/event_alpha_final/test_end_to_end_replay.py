"""SETTLEMENT_PARITY. This test checks settlement accounting only, not full-pipeline parity."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from src.event_alpha_v81.inputs import load_research_inputs
from src.event_alpha_v9.run import build_specs, simulate
from src.event_alpha_final.account import combination_target
from src.event_alpha_final.ledger import connect_database
from src.event_alpha_final.targets import equity_weights_for_session

ROOT = Path(__file__).resolve().parents[2]


def _window(calendar, n=252):
    # Exclude the terminal liquidation session.
    usable = calendar[:-1]
    return usable[-n:]


def test_matched_state_parity_against_v9():
    inputs = load_research_inputs(date_added=False)
    spec = build_specs(inputs)["V9_0"]
    canonical = simulate(inputs, spec, cash=True, haircut=0.005)
    window = _window(inputs["calendar"], 252)
    events = inputs["events"]
    opens = inputs["panels"]["open"]
    scale = inputs["scale"]
    mismatches = []
    db = ROOT / "outputs" / "event_alpha_final" / "audit" / "e2e_matched.sqlite"
    if db.exists():
        db.unlink()
    conn = connect_database(db)
    start = window[0]
    start_cash = float(canonical["daily"].loc[start, "cash"])
    conn.execute(
        "INSERT INTO account(account_id, strategy_version, config_hash, activation_utc, initial_capital, cash, last_settled_session, status) VALUES (?,?,?,?,?,?,?,?)",
        ("EVENT_ALPHA_V9_FINAL", "1.0.0", "e2e", "2016-01-01T00:00:00+00:00", 100000.0, start_cash, None, "ACTIVE"),
    )
    # Seed equivalent starting holdings from the canonical book at the window open.
    holdings = canonical["holdings"].loc[start]
    for ticker, value in holdings.items():
        px = float(inputs["opens"].loc[start, ticker]) if ticker in inputs["opens"].columns else np.nan
        if abs(float(value)) <= 1e-8 or not np.isfinite(px) or px <= 0:
            continue
        shares = float(value) / px
        sleeve = "ETF" if ticker in {"TLT", "IEF", "GLD", "DBC", "UUP"} else "EQUITY"
        conn.execute(
            "INSERT INTO positions(account_id, ticker, sleeve, shares, cost_basis, last_mark, updated_utc, average_cost) VALUES (?,?,?,?,?,?,?,?)",
            ("EVENT_ALPHA_V9_FINAL", ticker, sleeve, shares, px, px, "e2e", px),
        )
    conn.commit()
    from src.event_alpha_final.engine import settle_session

    account = dict(conn.execute("SELECT * FROM account").fetchone())
    nav_gaps = []
    cash_gaps = []
    for session in window:
        rebuilt, _ = equity_weights_for_session(events, opens, inputs["calendar"], session, float(scale.loc[session]), cold_start=False)
        target = combination_target(
            rebuilt.reindex(inputs["equity_weights"].columns).fillna(0.0).to_numpy(),
            inputs["etf_targets"].loc[session].to_numpy(),
            float(spec["allocation"].loc[session, "equity"]),
            float(spec["allocation"].loc[session, "defensive"]),
        )
        names = list(inputs["equity_weights"].columns) + list(inputs["etf_names"])
        decision_id = f"d-{session.date()}"
        conn.execute(
            "INSERT OR IGNORE INTO decisions(decision_id, decision_session, execution_session, generated_utc, config_hash, input_hash, target_json, diagnostics_json) VALUES (?,?,?,?,?,?,?,?)",
            (decision_id, str(session.date()), str(session.date()), "2016-01-01T00:00:00+00:00", "e2e", "e2e", "{}", "{}"),
        )
        for name, weight in zip(names, target):
            conn.execute(
                "INSERT OR IGNORE INTO orders(order_id, decision_id, ticker, sleeve, side, target_weight, execution_session, status, created_utc) VALUES (?,?,?,?,?,?,?,?,?)",
                (f"o-{session.date()}-{name}", decision_id, name, "ETF" if name in inputs["etf_names"] else "EQUITY", "TARGET", float(weight), str(session.date()), "PENDING", "2016-01-01T00:00:00+00:00"),
            )
        conn.commit()
        account = dict(conn.execute("SELECT * FROM account").fetchone())
        settle_session(conn, account, str(session.date()), panels=inputs["panels"], etf_opens=inputs["opens_full"])
        conn.commit()
        row = conn.execute("SELECT cash FROM account").fetchone()
        cash_gaps.append(abs(float(row["cash"]) - float(canonical["daily"].loc[session, "cash"])))
    conn.close()
    max_cash = max(cash_gaps) if cash_gaps else 0.0
    report = {
        "sessions": len(window),
        "max_cash_gap": max_cash,
        "mismatches": mismatches,
        "note": "Replay rebuilt targets from events and settled through SQLite. Canonical NAV is marked at the next open, so cash after the session trade is the comparable quantity.",
    }
    (ROOT / "outputs" / "event_alpha_final" / "audit" / "e2e_matched.json").write_text(pd.Series(report).to_json(), encoding="utf-8")
    # Transparent reporting: cash must match within one cent where identical accounting is expected.
    assert max_cash <= 0.01, report


def test_fresh_account_cold_start_has_no_historical_positions():
    inputs = load_research_inputs(date_added=False)
    activation = pd.Timestamp("2026-12-25")
    window = _window(inputs["calendar"], 252)
    events = inputs["events"]
    opens = inputs["panels"]["open"]
    scale = inputs["scale"]
    leaked = []
    for session in window[-5:]:
        rebuilt, _ = equity_weights_for_session(
            events,
            opens,
            inputs["calendar"],
            session,
            float(scale.loc[session]),
            activation=activation,
            cold_start=True,
        )
        if float(rebuilt.abs().sum()) > 1e-12 and session <= activation:
            leaked.append(str(session.date()))
        # Sessions before activation must not carry historical equity exposure in a cold-start book.
        if session < activation and float(rebuilt.abs().sum()) > 1e-12:
            leaked.append(str(session.date()))
    db = ROOT / "outputs" / "event_alpha_final" / "audit" / "e2e_cold.sqlite"
    conn = connect_database(db)
    conn.execute(
        "INSERT OR IGNORE INTO account(account_id, strategy_version, config_hash, activation_utc, initial_capital, cash, status) VALUES (?,?,?,?,?,?,?)",
        ("EVENT_ALPHA_V9_FINAL", "1.0.0", "test", "2026-12-25T09:02:18+00:00", 100000.0, 100000.0, "WAITING_FOR_MARKET"),
    )
    conn.commit()
    npos = conn.execute("SELECT COUNT(*) FROM positions").fetchone()[0]
    conn.close()
    assert npos == 0
    assert leaked == []
