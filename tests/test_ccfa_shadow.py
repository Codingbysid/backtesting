"""Tests for isolated CCFA Shadow forward paper books (P4, P6 vs. V1)."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from src.ccfa_shadow.config import write_default_shadow_config
from src.ccfa_shadow.dashboard import generate_shadow_dashboard
from src.ccfa_shadow.engine import (
    compare_shadow_over_identical_dates,
    compute_validated_ccfa_books,
    run_shadow_account,
    summarize_shadow_db,
)


def test_shadow_config_disabled_by_default(tmp_path):
    cfg_path = write_default_shadow_config(tmp_path / "shadow_config.json")
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert cfg["enabled"] is False
    assert cfg["mode"] == "SHADOW_DISABLED"
    assert cfg["initial_capital_usd"] == 100_000.0
    names = [a["strategy_name"] for a in cfg["accounts"]]
    assert "P4_80_20_basket_rv" in names
    assert "P6_70_30_mod_rv" in names

    proc = subprocess.run(
        [sys.executable, "scripts/run_ccfa_shadow.py", "--config", str(cfg_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "DISABLED by default" in proc.stdout


def test_shadow_no_backfill_idempotency_borrow_and_isolation(tmp_path):
    books, opens, cost_bps, borrow_bps, _, scores, sel_log = compute_validated_ccfa_books()
    fwd_start = "2026-10-15"

    p4_db = tmp_path / "p4.sqlite"
    p6_db = tmp_path / "p6.sqlite"
    v1_db = tmp_path / "v1.sqlite"

    # First run
    s_p4_1 = run_shadow_account(p4_db, "P4_80_20_basket_rv", books["P4_80_20_basket_rv"], opens, cost_bps, borrow_bps, scores, sel_log, fwd_start)
    s_p6_1 = run_shadow_account(p6_db, "P6_70_30_mod_rv", books["P6_70_30_mod_rv"], opens, cost_bps, borrow_bps, scores, sel_log, fwd_start)
    s_v1_1 = run_shadow_account(v1_db, "V1_production", books["V1_production"], opens, cost_bps, borrow_bps, scores, sel_log, fwd_start)

    assert s_p4_1["start_date"] >= fwd_start
    assert s_p6_1["start_date"] >= fwd_start
    assert s_p4_1["snapshot_count"] > 0
    # Borrow accounting must be positive whenever shorts (USO/pair) are held
    assert s_p4_1["total_borrow_bps"] > 0.0 or s_p6_1["total_borrow_bps"] > 0.0

    # First settled NAV must start cleanly from $100,000 + day-1 return (no historical pre-fwd profits)
    with sqlite3.connect(p4_db) as conn:
        first_nav = conn.execute("SELECT nav, net_ret FROM daily_nav ORDER BY date ASC LIMIT 1").fetchone()
        assert np.isclose(first_nav[0], 100_000.0 * (1.0 + first_nav[1]), rtol=1e-9)

    # Idempotent second run on same date
    s_p4_2 = run_shadow_account(p4_db, "P4_80_20_basket_rv", books["P4_80_20_basket_rv"], opens, cost_bps, borrow_bps, scores, sel_log, fwd_start)
    assert s_p4_2 == s_p4_1

    # Refuses backfilling to an earlier start date once initialized
    with pytest.raises(ValueError, match="backfilling forbidden"):
        run_shadow_account(p4_db, "P4_80_20_basket_rv", books["P4_80_20_basket_rv"], opens, cost_bps, borrow_bps, scores, sel_log, "2025-01-01")

    # Identical-date comparison & dashboard
    db_map = {"P4_80_20_basket_rv": p4_db, "P6_70_30_mod_rv": p6_db, "V1_production": v1_db}
    comp = compare_shadow_over_identical_dates(db_map)
    assert len(comp) == 3
    assert comp["common_bars"].nunique() == 1
    assert comp["start_date"].nunique() == 1
    assert comp["end_date"].nunique() == 1

    html_out = generate_shadow_dashboard(db_map, comp, out_html=tmp_path / "dash.html")
    assert html_out.exists()
    assert "plotly" in html_out.read_text(encoding="utf-8").lower()
