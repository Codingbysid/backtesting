"""
CLI Runner for CCFA Forward Shadow Accounts (`P4_80_20_basket_rv` & `P6_70_30_mod_rv`)
------------------------------------------------------------------------------------
Disabled by default (`outputs/ccfa_shadow/shadow_config.json`: `"enabled": false`).
Zero impact on production V1 (`scripts/paper_trade_us_gulf.py`, `data/paper_trading.db`) or AWS.

Usage:
    # Default: verifies disabled guard and exits safely without touching accounts
    python3 scripts/run_ccfa_shadow.py

    # Dry-run: verifies isolated DB creation, idempotency, fresh $100k start, and dashboard
    python3 scripts/run_ccfa_shadow.py --dry-run
"""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.ccfa_shadow.config import DEFAULT_CONFIG_PATH, load_shadow_config, write_default_shadow_config
from src.ccfa_shadow.dashboard import generate_shadow_dashboard
from src.ccfa_shadow.engine import (
    compare_shadow_over_identical_dates,
    compute_validated_ccfa_books,
    run_shadow_account,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="CCFA Shadow Paper Runner (Disabled by Default).")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--dry-run", action="store_true", help="Run isolated dry-run verification without enabling live shadow.")
    parser.add_argument("--dry-run-start", default="2026-10-01", help="Forward-only start date for dry-run verification.")
    parser.add_argument("--dashboard", type=Path, default=Path("outputs/ccfa_shadow/shadow_dashboard.html"))
    args = parser.parse_args()

    if not args.config.exists():
        write_default_shadow_config(args.config)
    cfg = load_shadow_config(args.config)

    if not args.dry_run and not cfg.get("enabled", False):
        print(
            f"[CCFA Shadow] DISABLED by default ({args.config}). "
            "No shadow accounts executed; V1 and AWS remain untouched. Pass --dry-run to validate."
        )
        return 0

    books, opens, cost_bps, borrow_bps, _, scores, selection_log = compute_validated_ccfa_books()
    fwd_start = args.dry_run_start if args.dry_run else (cfg.get("forward_start_date") or str(opens.index[-1].date()))
    cap = float(cfg.get("initial_capital_usd", 100_000.0))

    if args.dry_run:
        out_dir = Path("outputs/ccfa_shadow/dryrun")
        if out_dir.exists():
            shutil.rmtree(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        db_map = {
            "P4_80_20_basket_rv": out_dir / "dryrun_p4.sqlite",
            "P6_70_30_mod_rv": out_dir / "dryrun_p6.sqlite",
            "V1_production": out_dir / "dryrun_v1.sqlite",
        }
        mode_label = f"DRY-RUN PREVIEW ({fwd_start} -> {opens.index[-1].date()}, CONFIG DISABLED)"
    else:
        db_map = {acc["strategy_name"]: Path(acc["db_path"]) for acc in cfg["accounts"]}
        mode_label = f"ACTIVE SHADOW ({fwd_start} -> {opens.index[-1].date()})"

    summaries = []
    for name, db_path in db_map.items():
        summaries.append(
            run_shadow_account(
                db_path=db_path,
                strategy_name=name,
                weights=books[name],
                opens=opens,
                cost_bps=cost_bps,
                borrow_bps=borrow_bps,
                scores=scores,
                selection_log=selection_log,
                forward_start_date=fwd_start,
                initial_capital=cap,
            )
        )

    comp = compare_shadow_over_identical_dates(db_map, initial_capital=cap)
    dash = generate_shadow_dashboard(db_map, comp, out_html=args.dashboard, mode_label=mode_label)
    if not comp.empty:
        print("\n=== CCFA SHADOW IDENTICAL-DATE FORWARD COMPARISON ===")
        print(comp.to_string(index=False))
    print(f"\n[CCFA Shadow] Dashboard written -> {dash}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
