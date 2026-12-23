"""Frozen configuration for Event Alpha V12 SEC guidance revision research."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from src.event_alpha_v10.config import ROOT, resolve_sec_user_agent

REPORT_DIR = ROOT / "reports" / "event_v12"
OUT_DIR = ROOT / "outputs" / "event_v12"
SEC_CACHE_DIR = OUT_DIR / "sec_cache"
PARSER_VERSION = "v12.0.0"

# Pre-registered V12 portfolio matrix (frozen before evaluating any return outcomes).
V12_BOOKS: dict[str, dict] = {
    "V12_0": {"kind": "v9_ref", "v9_name": "V9_0", "label": "Frozen V9_0 benchmark", "benchmark": "V12_0"},
    "V12_1": {"kind": "v9_ref", "v9_name": "V9_2", "label": "Frozen V9_2 benchmark", "benchmark": "V12_1"},
    "V12_2": {"kind": "standalone", "sleeve": "S13", "label": "Standalone S13 annual revenue guidance up", "benchmark": "V12_0"},
    "V12_3": {"kind": "standalone", "sleeve": "S14", "label": "Standalone S14 annual EPS guidance up", "benchmark": "V12_0"},
    "V12_4": {"kind": "standalone", "sleeve": "S15", "label": "Standalone S15 joint rev+EPS guidance up", "benchmark": "V12_0"},
    "V12_5": {"kind": "combo", "base": "V9_0", "base_w": 0.80, "sleeve_w": {"S13": 0.20}, "label": "80% V9_0 + 20% S13", "benchmark": "V12_0"},
    "V12_6": {"kind": "combo", "base": "V9_0", "base_w": 0.80, "sleeve_w": {"S14": 0.20}, "label": "80% V9_0 + 20% S14", "benchmark": "V12_0"},
    "V12_7": {"kind": "combo", "base": "V9_0", "base_w": 0.80, "sleeve_w": {"S15": 0.20}, "label": "80% V9_0 + 20% S15", "benchmark": "V12_0"},
    "V12_8": {"kind": "combo", "base": "V9_2", "base_w": 0.80, "sleeve_w": {"S13": 0.20}, "label": "80% V9_2 + 20% S13", "benchmark": "V12_1"},
    "V12_9": {"kind": "combo", "base": "V9_2", "base_w": 0.80, "sleeve_w": {"S14": 0.20}, "label": "80% V9_2 + 20% S14", "benchmark": "V12_1"},
    "V12_10": {"kind": "combo", "base": "V9_2", "base_w": 0.80, "sleeve_w": {"S15": 0.20}, "label": "80% V9_2 + 20% S15", "benchmark": "V12_1"},
}

ERA_WINDOWS: tuple[tuple[str, str, str], ...] = (
    ("2016_2018", "2016-01-01", "2018-12-31"),
    ("2019_2021", "2019-01-01", "2021-12-31"),
    ("2022_2024", "2022-01-01", "2024-12-31"),
    ("2025_2026", "2025-01-01", "2026-12-14"),
)


@dataclass(frozen=True)
class V12Config:
    root: Path = ROOT
    report_dir: Path = REPORT_DIR
    out_dir: Path = OUT_DIR
    sec_cache_dir: Path = SEC_CACHE_DIR
    earnings_8k_path: Path = ROOT / "outputs" / "event_alpha_v5" / "earnings_8k.parquet"
    universe_path: Path = ROOT / "outputs" / "event_alpha_v5" / "universe_sp500.csv"
    pit_snapshots_path: Path = ROOT / "outputs" / "event_v10" / "pit_snapshots.parquet"
    eval_start: str = "2016-01-04"
    eval_end: str = "2026-12-14"
    pilot_size: int = 120
    expansion_max_docs: int = 1000
    seed: int = 42
    parser_version: str = PARSER_VERSION
    # SEC fair-access rate limiting (conservative >= 0.25s)
    sec_min_interval_sec: float = 0.25
    sec_max_retries: int = 3
    sec_backoff_base_sec: float = 1.5
    sec_timeout_sec: float = 25.0
    # Extraction quality screening gates (Phase D)
    min_review_records: int = 60
    min_precision_gate: float = 0.95
    min_exact_accuracy_gate: float = 0.90
    # Compute-saving research screening gates (Section 14)
    min_events_gate: int = 100
    min_issuers_gate: int = 20
    primary_horizon: int = 40
    horizons: tuple[int, ...] = (5, 10, 20, 40, 60)
    random_control_draws: int = 500
    bootstrap_draws: int = 5000
    bootstrap_blocks: tuple[int, ...] = (20, 60)
    # Frozen portfolio parameters
    target_vol: float = 0.08
    max_gross: float = 1.00
    max_pos: float = 0.10
    max_sector: float = 0.30
    max_concurrent: int = 15
    equity_cost_bps: float = 15.0
    etf_cost_bps: float = 5.0
    cash_haircut: float = 0.005
    start_nav: float = 100_000.0
    # Frozen headline targets
    target_net_sharpe: float = 1.50
    target_cagr: float = 0.10
    stretch_cagr: float = 0.15
    target_max_dd: float = 0.15
    min_entries_per_week: float = 1.50
    preferred_entries_band: tuple[float, float] = (1.50, 2.00)


__all__ = [
    "ROOT",
    "REPORT_DIR",
    "OUT_DIR",
    "SEC_CACHE_DIR",
    "PARSER_VERSION",
    "V12_BOOKS",
    "ERA_WINDOWS",
    "V12Config",
    "resolve_sec_user_agent",
]
