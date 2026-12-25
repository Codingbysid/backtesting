"""Frozen V9_0 paper configuration and canonical hash."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from src.event_alpha.config import EQUITY_UNIVERSE
from src.event_alpha_v71.config import CASH_HAIRCUT, EQUITY_COST_BPS, ETF_COST_BPS, ETF_UNIVERSE, START_NAV, VOL_TARGET
from src.event_alpha_v72.config import ROOT

CONFIG_PATH = ROOT / "config" / "event_alpha_final" / "v9_0.json"
FROZEN_REPORT_PATH = ROOT / "reports" / "event_alpha_final" / "FROZEN_CONFIGURATION.json"
ACCOUNT_ID = "EVENT_ALPHA_V9_FINAL"
DB_PATH = ROOT / "data" / "event_alpha_v9_final.sqlite"
OUT_DIR = ROOT / "outputs" / "event_alpha_final"
LIVE_DIR = OUT_DIR / "live_data"
LOCK_PATH = OUT_DIR / "runner.lock"
CCFA_DB = ROOT / "data" / "paper_trading.db"

CANONICAL = {
    "strategy_id": "EVENT_ALPHA_V9_0_FINAL",
    "strategy_version": "1.0.0",
    "research_reference": "V9_0",
    "mode": "PAPER_ONLY",
    "initial_capital": float(START_NAV),
    "universe_size": len(EQUITY_UNIVERSE),
    "s1_hold": 60,
    "s2_hold": 20,
    "s4_hold": 20,
    "s2_multiplier": 1.5,
    "etfs": list(ETF_UNIVERSE),
    "lookback": 63,
    "min_obs": 20,
    "extra_lag": 1,
    "target_vol": float(VOL_TARGET),
    "equity_bps": float(EQUITY_COST_BPS),
    "etf_bps": float(ETF_COST_BPS),
    "haircut": float(CASH_HAIRCUT),
}


def canonical_json(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)


def config_hash(payload: dict | None = None) -> str:
    body = payload if payload is not None else load_config()
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()


def load_config(path: Path | None = None) -> dict:
    target = Path(path) if path is not None else CONFIG_PATH
    payload = json.loads(target.read_text(encoding="utf-8"))
    verify_against_source(payload)
    return payload


def verify_against_source(payload: dict) -> None:
    if payload.get("strategy_id") != CANONICAL["strategy_id"]:
        raise ValueError("Unexpected strategy_id")
    if payload.get("strategy_version") != CANONICAL["strategy_version"]:
        raise ValueError("Unexpected strategy_version")
    if payload.get("research_reference") != "V9_0":
        raise ValueError("Research reference must remain V9_0")
    if payload.get("mode") != "PAPER_ONLY":
        raise ValueError("Mode must remain PAPER_ONLY")
    if payload.get("real_money_enabled") or payload.get("broker_execution_enabled"):
        raise ValueError("Real-money execution is prohibited")
    if float(payload["initial_capital"]) != CANONICAL["initial_capital"]:
        raise ValueError("Initial capital mismatch")
    if payload.get("universe") != "FROZEN_V9_121_EQUITIES" or CANONICAL["universe_size"] != 121:
        raise ValueError("Universe mismatch")
    sleeves = payload["equity_sleeves"]
    if int(sleeves["S1"]["hold_sessions"]) != 60:
        raise ValueError("S1 holding period mismatch")
    if int(sleeves["S2"]["hold_sessions"]) != 20:
        raise ValueError("S2 holding period mismatch")
    if float(sleeves["S2"]["sector_excess_vol_multiplier"]) != 1.5:
        raise ValueError("S2 volatility multiplier mismatch")
    if int(sleeves["S4"]["hold_sessions"]) != 20:
        raise ValueError("S4 holding period mismatch")
    if list(payload["defensive_etfs"]) != CANONICAL["etfs"]:
        raise ValueError("Defensive ETF list mismatch")
    alloc = payload["allocation"]
    if alloc["method"] != "EQUAL_RISK" or alloc["mode"] != "combination":
        raise ValueError("Allocation method mismatch")
    if int(alloc["lookback_sessions"]) != 63 or int(alloc["minimum_observations"]) != 20:
        raise ValueError("Allocation lookback mismatch")
    if int(alloc["extra_lag"]) != 1:
        raise ValueError("Allocation extra lag mismatch")
    if float(alloc["annual_volatility_target"]) != 0.08:
        raise ValueError("Volatility target mismatch")
    if float(alloc["maximum_gross_exposure"]) != 1.0:
        raise ValueError("Gross exposure mismatch")
    if alloc.get("allow_leverage") or alloc.get("allow_borrowing"):
        raise ValueError("Leverage and borrowing are prohibited")
    if float(payload["costs"]["equity_one_way_bps"]) != 15.0:
        raise ValueError("Equity cost mismatch")
    if float(payload["costs"]["etf_one_way_bps"]) != 5.0:
        raise ValueError("ETF cost mismatch")
    cash = payload["cash"]
    if not cash.get("enabled") or cash.get("source") != "TREASURY_COUPON_EQUIVALENT":
        raise ValueError("Cash source mismatch")
    if float(cash["annual_haircut"]) != 0.005 or float(cash["minimum_annual_rate"]) != 0.0:
        raise ValueError("Cash haircut mismatch")
    if cash.get("day_count") != "ACT_ACT":
        raise ValueError("Day count mismatch")
    exe = payload["execution"]
    if exe.get("calendar") != "XNYS" or exe.get("fill") != "NEXT_ELIGIBLE_OPEN":
        raise ValueError("Execution convention mismatch")
    if exe.get("terminal_liquidation"):
        raise ValueError("Forward paper must not liquidate at the last data row")
    research = payload["research"]
    if research.get("cagr_optimization") or research.get("parameter_search") or research.get("alternative_books"):
        raise ValueError("Research search flags must remain disabled")


def write_frozen_copy(payload: dict | None = None) -> dict:
    body = payload if payload is not None else load_config()
    digest = config_hash(body)
    record = {"config": body, "config_hash": digest, "canonical": CANONICAL}
    FROZEN_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    FROZEN_REPORT_PATH.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record
