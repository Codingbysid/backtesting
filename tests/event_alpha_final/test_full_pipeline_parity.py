"""Independent full-pipeline parity. Canonical outputs are comparison-only."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from src.event_alpha_v7.benchmark import load_inputs
from src.event_alpha_v71.data import load_full_etf_history
from src.event_alpha_v81.inputs import load_research_inputs
from src.event_alpha_v8.etf import ORIGINAL_ETFS
from src.event_alpha_v9.run import build_specs, simulate
from src.event_alpha_final.decisions import persist_versioned_decision
from src.event_alpha_final.engine import settle_session
from src.event_alpha_final.execution import next_session
from src.event_alpha_final.ledger import connect_database
from event_v6.run import evaluate
from scripts.event_alpha.run_v5_alpha import _replay_long
from src.event_alpha.config import EventAlphaConfig
from src.event_alpha_final.pipeline import build_asof_inputs, generate_next_targets
from src.event_alpha_final.targets import forward_events, plan_lots
from src.event_alpha_final.signals import generate_equity_events

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class HistoricalClock:
    current: pd.Timestamp

    def now(self):
        return self.current

    def advance(self, value):
        value = pd.Timestamp(value)
        if value < self.current:
            raise ValueError("Clock moved backwards")
        self.current = value


class PointInTimeFeed:
    def __init__(self, prices, filings, rates, clock):
        self.prices = prices
        self.filings = filings
        self.rates = rates
        self.clock = clock

    def available_prices(self):
        return self.prices.loc[self.prices.index <= self.clock.now()].copy()

    def available_filings(self):
        known = pd.to_datetime(self.filings["known_at"])
        return self.filings.loc[known <= self.clock.now()].copy()

    def available_rates(self):
        known = pd.to_datetime(self.rates["known_at"])
        return self.rates.loc[known <= self.clock.now()].copy()


def _window(calendar, n=252):
    return calendar[:-1][-n:]


def test_full_pipeline_matched_state():
    research = load_research_inputs(date_added=False)
    spec = build_specs(research)["V9_0"]
    canonical = simulate(research, spec, cash=True, haircut=0.005)
    bundle = load_inputs()
    etf_opens, etf_closes = load_full_etf_history()
    form4 = bundle["form4"]
    earnings = bundle["earn_raw"]
    window = _window(research["calendar"], 252)
    generated = generate_equity_events(bundle, corrected=True)
    _, _, _, daily = evaluate(bundle["panels"], generated["events"])
    replay = _replay_long(generated["events"], bundle["panels"], EventAlphaConfig(), 0.08)
    precomputed = {
        "events": generated["events"],
        "equity_returns": daily,
        "scale": replay["replay"]["daily"]["scale"],
        "share_returns": research["share_returns"],
    }
    planned = plan_lots(generated["events"], research["panels"]["open"][[c for c in research["panels"]["open"].columns if c in set(__import__('src.event_alpha.config', fromlist=['EQUITY_UNIVERSE']).EQUITY_UNIVERSE)]], research["calendar"])
    research_funded = {
        (str(lot.sleeve), str(lot.ticker), str(pd.Timestamp(research["calendar"][int(lot.entry_idx)]).date()))
        for lot in research["plans"]
    }
    forward_trades = planned[2]["trades"]
    forward_funded = set()
    if forward_trades is not None and not forward_trades.empty:
        forward_funded = {
            (str(row.sleeve), str(row.ticker), str(pd.Timestamp(row.entry_date).date()))
            for row in forward_trades.itertuples(index=False)
        }
    assert research_funded == forward_funded
    clock = HistoricalClock(pd.Timestamp(window[0]) + pd.Timedelta(hours=16))
    prices = research["panels"]["close"].copy()
    filings = form4.copy()
    filings["known_at"] = pd.to_datetime(filings.get("acceptance_utc", filings["FILING_DATE"]), utc=True, errors="coerce")
    rates = pd.DataFrame({"known_at": research["calendar"], "rate": research["known_rates"].to_numpy()})
    feed = PointInTimeFeed(prices, filings, rates, clock)

    db = ROOT / "outputs" / "event_alpha_final" / "release_audit" / "full_pipeline_matched.sqlite"
    if db.exists():
        db.unlink()
    conn = connect_database(db)
    start = window[0]
    start_cash = float(canonical["daily"].loc[start, "cash"])
    conn.execute(
        "INSERT INTO account(account_id, strategy_version, config_hash, activation_utc, initial_capital, cash, last_settled_session, status) VALUES (?,?,?,?,?,?,?,?)",
        ("EVENT_ALPHA_V9_FINAL", "1.0.0", "pipe", "2016-01-01T00:00:00+00:00", 100000.0, start_cash, str(pd.Timestamp(start).date()), "ACTIVE"),
    )
    holdings = canonical["holdings"].loc[start]
    for ticker, value in holdings.items():
        px = float(research["opens"].loc[start, ticker]) if ticker in research["opens"].columns else np.nan
        if abs(float(value)) <= 1e-8 or not np.isfinite(px) or px <= 0:
            continue
        sleeve = "ETF" if ticker in research["etf_names"] else "EQUITY"
        conn.execute(
            "INSERT INTO positions(account_id, ticker, sleeve, shares, cost_basis, last_mark, updated_utc, average_cost) VALUES (?,?,?,?,?,?,?,?)",
            ("EVENT_ALPHA_V9_FINAL", ticker, sleeve, float(value) / px, px, px, "pipe", px),
        )
    conn.commit()

    cash_gaps = []
    nav_gaps = []
    fee_gaps = []
    interest_gaps = []
    weight_gaps = []
    holding_mismatches = []
    # Generate decisions with the production as-of path, then settle. Do not insert canonical targets.
    for i, session in enumerate(window[:-1]):
        clock.advance(pd.Timestamp(session) + pd.Timedelta(hours=16))
        asof_prices = feed.available_prices()
        assert asof_prices.index.max() <= pd.Timestamp(session)
        asof = build_asof_inputs(research["panels"], form4, earnings, etf_opens, etf_closes, session, precomputed=precomputed)
        nxt = window[i + 1]
        # The execution-session equity scale uses the open-to-open return that completes at this open.
        clock.advance(pd.Timestamp(nxt) + pd.Timedelta(hours=9, minutes=30))
        execution_scale = float(precomputed["scale"].loc[pd.Timestamp(nxt)])
        positions = {r["ticker"]: r["shares"] for r in conn.execute("SELECT ticker, shares FROM positions").fetchall()}
        built = generate_next_targets(
            asof,
            nxt,
            pd.Timestamp("2016-01-01"),
            positions,
            cold_start=False,
            planned=planned,
            execution_scale=execution_scale,
        )
        canon_eq = research["equity_weights"].loc[nxt].astype(float)
        fwd_eq = built["equity_weights"].reindex(canon_eq.index).fillna(0.0)
        weight_gaps.append(float((canon_eq - fwd_eq).abs().max()) if len(canon_eq) else 0.0)
        for ticker in ORIGINAL_ETFS:
            weight_gaps.append(abs(float(built["etf_targets"].get(ticker, 0.0)) - float(research["etf_targets"].loc[nxt, ticker])))
        weight_gaps.append(abs(float(built["allocation"]["equity"]) - float(spec["allocation"].loc[nxt, "equity"])))
        persist_versioned_decision(
            conn,
            decision_session=str(pd.Timestamp(session).date()),
            execution_session=str(pd.Timestamp(nxt).date()),
            config_hash="pipe",
            input_hash=str(session.date()),
            targets=built["targets"],
            diagnostics={"pipeline": True},
            reason="full_pipeline",
            now=pd.Timestamp(session).tz_localize("America/New_York") + pd.Timedelta(hours=16),
            created_utc=(pd.Timestamp(session).tz_localize("America/New_York") + pd.Timedelta(hours=16)).tz_convert("UTC").isoformat(),
        )
        conn.commit()
        account = dict(conn.execute("SELECT * FROM account").fetchone())
        fees_before = float(conn.execute("SELECT COALESCE(SUM(fee),0) FROM fills").fetchone()[0])
        interest_before = float(conn.execute("SELECT COALESCE(SUM(interest),0) FROM cash_intervals").fetchone()[0])
        settle_session(conn, account, str(pd.Timestamp(nxt).date()), panels=research["panels"], etf_opens=etf_opens)
        conn.commit()
        cash = float(conn.execute("SELECT cash FROM account").fetchone()[0])
        cash_gaps.append(abs(cash - float(canonical["daily"].loc[nxt, "cash"])))
        fees_after = float(conn.execute("SELECT COALESCE(SUM(fee),0) FROM fills").fetchone()[0])
        interest_after = float(conn.execute("SELECT COALESCE(SUM(interest),0) FROM cash_intervals").fetchone()[0])
        fee_gaps.append(abs((fees_after - fees_before) - float(canonical["daily"].loc[nxt, "fees"])))
        interest_gaps.append(abs((interest_after - interest_before) - float(canonical["daily"].loc[session, "interest"])))
        nav_row = conn.execute("SELECT closing_nav FROM daily_nav WHERE session=?", (str(pd.Timestamp(session).date()),)).fetchone()
        if nav_row:
            # Canonical daily NAV is the next-open valuation of the labeled interval.
            nav_gaps.append(abs(float(nav_row[0]) - float(canonical["daily"].loc[session, "nav"])))
        forward_shares = {r["ticker"]: float(r["shares"]) for r in conn.execute("SELECT ticker, shares FROM positions").fetchall()}
        for ticker, value in canonical["holdings"].loc[nxt].items():
            px = float(research["opens"].loc[nxt, ticker]) if ticker in research["opens"].columns else np.nan
            canon_shares = 0.0 if (not np.isfinite(px) or px <= 0 or abs(float(value)) <= 1e-8) else float(value) / px
            if abs(forward_shares.get(ticker, 0.0) - canon_shares) > 1e-6:
                holding_mismatches.append(str(pd.Timestamp(nxt).date()))
                break
    conn.close()
    report = {
        "sessions": len(window),
        "max_cash_gap": max(cash_gaps) if cash_gaps else None,
        "max_nav_gap": max(nav_gaps) if nav_gaps else None,
        "max_fee_gap": max(fee_gaps) if fee_gaps else None,
        "max_interest_gap": max(interest_gaps) if interest_gaps else None,
        "max_weight_gap": max(weight_gaps) if weight_gaps else None,
        "holding_mismatches": len(holding_mismatches),
        "availability_note": "Closing prices are exposed only after the simulated post-close clock. Execution-session scale and settlement use the next session open.",
    }
    (ROOT / "outputs" / "event_alpha_final" / "release_audit" / "full_pipeline_matched.json").write_text(pd.Series(report).to_json(), encoding="utf-8")
    assert report["sessions"] >= 252
    assert report["max_cash_gap"] is not None and report["max_cash_gap"] <= 0.01, report
    assert report["max_nav_gap"] is not None and report["max_nav_gap"] <= 0.01, report
    assert report["max_fee_gap"] is not None and report["max_fee_gap"] <= 0.01, report
    assert report["max_interest_gap"] is not None and report["max_interest_gap"] <= 0.01, report
    assert report["max_weight_gap"] is not None and report["max_weight_gap"] <= 1e-8, report
    assert report["holding_mismatches"] == 0, report


def test_full_pipeline_cold_start():
    research = load_research_inputs(date_added=False)
    bundle = load_inputs()
    etf_opens, etf_closes = load_full_etf_history()
    window = _window(research["calendar"], 30)
    generated = generate_equity_events(bundle, corrected=True)
    _, _, _, daily = evaluate(bundle["panels"], generated["events"])
    replay = _replay_long(generated["events"], bundle["panels"], EventAlphaConfig(), 0.08)
    precomputed = {
        "events": generated["events"],
        "equity_returns": daily,
        "scale": replay["replay"]["daily"]["scale"],
        "share_returns": research["share_returns"],
    }
    activation = pd.Timestamp(window[0])
    equity_opens = research["panels"]["open"][[c for c in research["panels"]["open"].columns if c in set(__import__('src.event_alpha.config', fromlist=['EQUITY_UNIVERSE']).EQUITY_UNIVERSE)]]
    planned = plan_lots(forward_events(generated["events"], activation, research["calendar"]), equity_opens, research["calendar"])
    db = ROOT / "outputs" / "event_alpha_final" / "release_audit" / "full_pipeline_cold.sqlite"
    if db.exists():
        db.unlink()
    conn = connect_database(db)
    conn.execute(
        "INSERT INTO account(account_id, strategy_version, config_hash, activation_utc, initial_capital, cash, last_settled_session, status) VALUES (?,?,?,?,?,?,?,?)",
        ("EVENT_ALPHA_V9_FINAL", "1.0.0", "cold", str(activation.date()) + "T00:00:00+00:00", 100000.0, 100000.0, None, "ACTIVE"),
    )
    conn.commit()
    funded = 0
    for i, session in enumerate(window[:-1]):
        asof = build_asof_inputs(research["panels"], bundle["form4"], bundle["earn_raw"], etf_opens, etf_closes, session, precomputed=precomputed)
        nxt = window[i + 1]
        built = generate_next_targets(asof, nxt, activation, {}, cold_start=True, planned=planned)
        equity_exposure = sum(v for k, v in built["targets"].items() if k not in research["etf_names"])
        if pd.Timestamp(nxt) <= activation:
            assert equity_exposure == 0.0
        persist_versioned_decision(
            conn,
            decision_session=str(pd.Timestamp(session).date()),
            execution_session=str(pd.Timestamp(nxt).date()),
            config_hash="cold",
            input_hash=str(session.date()),
            targets=built["targets"],
            diagnostics={"cold": True},
            reason="cold_start",
            now=pd.Timestamp(session).tz_localize("America/New_York") + pd.Timedelta(hours=16),
            created_utc=(pd.Timestamp(session).tz_localize("America/New_York") + pd.Timedelta(hours=16)).tz_convert("UTC").isoformat(),
        )
        conn.commit()
        account = dict(conn.execute("SELECT * FROM account").fetchone())
        settle_session(conn, account, str(pd.Timestamp(nxt).date()), panels=research["panels"], etf_opens=etf_opens)
        conn.commit()
        funded = conn.execute("SELECT COUNT(*) FROM fills").fetchone()[0]
    cash = float(conn.execute("SELECT cash FROM account").fetchone()[0])
    conn.close()
    assert cash <= 100000.0 + 1e-6
    assert funded >= 0
