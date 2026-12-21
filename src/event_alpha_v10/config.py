"""Frozen configuration for Event Alpha V10 fundamental research."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = ROOT / "reports" / "event_v10"
OUT_DIR = ROOT / "outputs" / "event_v10"
SEC_CACHE_DIR = OUT_DIR / "sec_cache"

EXCLUDED_SECTORS_ACCRUAL_WC: frozenset[str] = frozenset({"Financials", "RealEstate"})

# Pre-registered V10 portfolio matrix (frozen before viewing any candidate results).
# Format: book_id -> dict describing capital budgets (sum <= 1.0).
V10_BOOKS: dict[str, dict] = {
    "V10_0": {"kind": "v9_ref", "v9_name": "V9_0", "label": "Reproduced V9_0 (equal-risk cash-inclusive)", "benchmark": "V10_0"},
    "V10_1": {"kind": "v9_ref", "v9_name": "V9_1", "label": "Reproduced V9_1 (equity-only cash reference)", "benchmark": "V10_1"},
    "V10_2": {"kind": "v9_ref", "v9_name": "V9_2", "label": "Reproduced V9_2 (60/40 balanced benchmark)", "benchmark": "V10_2"},
    "V10_3": {"kind": "standalone", "sleeve": "S10", "label": "Standalone S10 earnings quality", "benchmark": "V10_1"},
    "V10_4": {"kind": "standalone", "sleeve": "S11", "label": "Standalone S11 fundamental acceleration", "benchmark": "V10_1"},
    "V10_5": {"kind": "standalone", "sleeve": "S12", "label": "Standalone S12 working-capital efficiency", "benchmark": "V10_1"},
    "V10_6": {"kind": "combo", "base": "V9_0", "base_w": 0.80, "fund_w": {"S10": 0.20}, "label": "80% V9_0 + 20% S10", "benchmark": "V10_0"},
    "V10_7": {"kind": "combo", "base": "V9_0", "base_w": 0.80, "fund_w": {"S11": 0.20}, "label": "80% V9_0 + 20% S11", "benchmark": "V10_0"},
    "V10_8": {"kind": "combo", "base": "V9_0", "base_w": 0.80, "fund_w": {"S12": 0.20}, "label": "80% V9_0 + 20% S12", "benchmark": "V10_0"},
    "V10_9": {"kind": "combo", "base": "V9_2", "base_w": 0.80, "fund_w": {"S10": 0.20}, "label": "80% V9_2 + 20% S10", "benchmark": "V10_2"},
    "V10_10": {"kind": "combo", "base": "V9_2", "base_w": 0.80, "fund_w": {"S11": 0.20}, "label": "80% V9_2 + 20% S11", "benchmark": "V10_2"},
    "V10_11": {"kind": "combo", "base": "V9_2", "base_w": 0.80, "fund_w": {"S12": 0.20}, "label": "80% V9_2 + 20% S12", "benchmark": "V10_2"},
    "V10_12": {"kind": "combo", "base": "V9_0", "base_w": 0.70, "fund_w": {"S10": 0.10, "S11": 0.10, "S12": 0.10}, "label": "70% V9_0 + 10% S10 + 10% S11 + 10% S12", "benchmark": "V10_0"},
    "V10_13": {"kind": "combo", "base": "V9_2", "base_w": 0.70, "fund_w": {"S10": 0.10, "S11": 0.10, "S12": 0.10}, "label": "70% V9_2 + 10% S10 + 10% S11 + 10% S12", "benchmark": "V10_2"},
}


@dataclass(frozen=True)
class V10Config:
    root: Path = ROOT
    report_dir: Path = REPORT_DIR
    out_dir: Path = OUT_DIR
    sec_cache_dir: Path = SEC_CACHE_DIR
    eval_start: str = "2016-01-04"
    eval_end: str = "2026-12-14"
    sec_start_year: int = 2013
    min_peers: int = 10
    max_statement_age_days: int = 180
    s10_hold: int = 60
    s11_hold: int = 40
    s12_hold: int = 40
    top_quantile: float = 0.80
    winsor_low: float = 0.025
    winsor_high: float = 0.975
    target_vol: float = 0.08
    max_gross: float = 1.00
    max_pos: float = 0.10
    max_sector: float = 0.30
    max_concurrent: int = 15
    nominal_lot_weight: float = 1.0 / 12.0
    equity_cost_bps: float = 15.0
    etf_cost_bps: float = 5.0
    cash_haircut: float = 0.005
    extra_cash_haircut: float = 0.015
    start_nav: float = 100_000.0
    bootstrap_draws: int = 5000
    bootstrap_seed: int = 42
    bootstrap_blocks: tuple[int, ...] = (20, 60)
    random_control_draws: int = 500
    sec_min_interval_sec: float = 0.13
    sec_max_retries: int = 4
    horizons: tuple[int, ...] = (5, 10, 20, 40, 60)
    prior_cumulative_trials: int = 64  # V1–V9 prior documented trials


def resolve_sec_user_agent() -> str:
    """Resolve legitimate descriptive SEC EDGAR User-Agent from environment or local git config."""
    env_ua = os.environ.get("SEC_USER_AGENT", "").strip()
    if env_ua:
        return env_ua
    try:
        name = subprocess.check_output(["git", "config", "user.name"], cwd=ROOT, text=True).strip()
    except Exception:
        name = ""
    try:
        email = subprocess.check_output(["git", "config", "user.email"], cwd=ROOT, text=True).strip()
    except Exception:
        email = ""
    if name and email:
        return f"EventAlphaV10Research/1.0 ({name}; {email})"
    raise RuntimeError(
        "SEC_USER_AGENT environment variable is not set and local git user.name/user.email "
        "could not be resolved. Set SEC_USER_AGENT to a descriptive application + contact string."
    )


def ensure_run_dir(base_dir: Path | None = None, run_id: str | None = None) -> Path:
    """Create a non-overwriting run directory under outputs/event_v10/."""
    base = base_dir or OUT_DIR
    base.mkdir(parents=True, exist_ok=True)
    if run_id:
        candidate = base / run_id
        candidate.mkdir(parents=True, exist_ok=True)
        return candidate
    idx = 1
    while True:
        candidate = base / f"run_{idx:03d}"
        if not candidate.exists():
            candidate.mkdir(parents=True, exist_ok=False)
            return candidate
        idx += 1
