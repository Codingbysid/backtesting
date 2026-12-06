"""
CLI Runner for Cross-Layer Chokepoint Friction Alpha (CCFA)
-----------------------------------------------------------
Usage:
    python3 run_ccfa.py --region hormuz --gdelt-csv data/gdelt_hormuz_5y.csv --open
    python3 run_ccfa.py --region us_gulf --gdelt-csv data/gdelt_gulf_5y.csv --ais-csv data/noaa_gulf_ais_5y.csv --open
"""

import argparse
import sys
from typing import List

import pandas as pd

from src.backtest.diagnostics import OverfittingDiagnostics
from src.backtest.engine import BacktestEngine
from src.backtest.tearsheet import TearsheetGenerator
from src.ccfa_strategy import CCFAStrategy
from src.config import BacktestConfig
from src.data.market_data import fetch_next_open_returns
from src.data.osint_data import load_osint_panel


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run 5-year CCFA zero-lookahead backtest.")
    parser.add_argument("--region", choices=["hormuz", "us_gulf"], default="hormuz")
    parser.add_argument("--tickers", nargs="+", default=["FRO", "STNG", "USO"])
    parser.add_argument("--benchmark", default="USO")
    parser.add_argument("--start", default="2021-12-01")
    parser.add_argument("--end", default="2026-11-30")
    parser.add_argument("--frequency", default="B", help="Decision frequency (B=daily, W-FRI=weekly).")
    parser.add_argument("--tx-cost-bps", type=float, default=10.0)
    parser.add_argument("--gdelt-csv", default=None, help="Path to 5-year BigQuery GDELT CSV.")
    parser.add_argument("--ais-csv", default=None, help="Optional path to NOAA NDBC/AIS daily CSV.")
    parser.add_argument(
        "--real-ais-path",
        default=None,
        help="Optional path to real MarineCadastre tanker AIS daily CSV/Parquet (kept in separate columns).",
    )
    parser.add_argument(
        "--fusion-mode",
        choices=["separate_z", "ais_only", "buoy_only"],
        default="separate_z",
        help="Sensor fusion mode for physical friction z-score.",
    )
    parser.add_argument(
        "--max-buoy-staleness",
        type=int,
        default=3,
        help="Maximum calendar days to forward-fill buoy metrics before masking to NaN.",
    )
    parser.add_argument(
        "--strict-no-buoy-ffill",
        action="store_true",
        help="Only use buoy telemetry on exact observed days (buoy_age_days <= 0).",
    )
    parser.add_argument("--refresh-osint", action="store_true", help="Ignore cached OSINT parquet.")
    parser.add_argument("--output", default="outputs/ccfa_tearsheet.html")
    parser.add_argument("--open", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    all_tickers: List[str] = list(dict.fromkeys(list(args.tickers) + [args.benchmark]))
    periods_per_year = 252 if args.frequency.upper() in ("B", "D") else 52

    cfg = BacktestConfig(
        tickers=tuple(args.tickers),
        benchmark_ticker=args.benchmark,
        start_date=args.start,
        end_date=args.end,
        frequency=args.frequency,
        periods_per_year=periods_per_year,
        tx_cost_bps=args.tx_cost_bps,
    )

    print("=" * 76)
    print(f"CCFA ZERO-LOOKAHEAD BACKTEST — Region: {args.region.upper()}")
    print("=" * 76)

    print("\n[1/5] Loading 5-year OSINT exogenous panel...")
    exog_panel = load_osint_panel(
        region=args.region,
        start_date=cfg.start_date,
        end_date=cfg.end_date,
        gdelt_csv=args.gdelt_csv,
        ais_csv=args.ais_csv,
        real_ais_path=args.real_ais_path,
        max_buoy_staleness_days=args.max_buoy_staleness,
        cache_path=f"outputs/osint_{args.region}_5y.parquet",
        force_refresh=args.refresh_osint,
    )

    strategy = CCFAStrategy(
        exog_panel=exog_panel,
        z_window=60,
        hold_bars=5,
        fusion_mode=args.fusion_mode,
        strict_no_buoy_ffill=args.strict_no_buoy_ffill,
    )

    print("[2/5] Fetching market data & aligning strict Next-Open returns...")
    prices, next_open_returns = fetch_next_open_returns(
        tickers=all_tickers,
        start_date=cfg.start_date,
        end_date=cfg.end_date,
        frequency=cfg.frequency,
    )

    print("[3/5] Generating causal target weights...")
    weights = strategy.generate_weights(prices[list(cfg.tickers)])

    print("[4/5] Running vectorized backtest (+1 bar delay stress test & 1,000x MC)...")
    engine = BacktestEngine(cfg)
    results = engine.run(weights, next_open_returns, benchmark_ticker=cfg.benchmark_ticker)
    delay_results = engine.run(
        weights, next_open_returns, benchmark_ticker=cfg.benchmark_ticker, extra_delay_bars=1
    )

    perf_df = pd.DataFrame(
        {
            "In-Sample (60%)": results["is_metrics"],
            "Out-of-Sample (40%)": results["oos_metrics"],
            "Full Period": results["full_metrics"],
            "+1 Bar Delay": delay_results["full_metrics"],
            f"Benchmark ({cfg.benchmark_ticker})": results["bench_metrics"],
        }
    )
    print("\n" + perf_df.to_string())
    print(f"\nRank IC                : {results['ic']:+.4f} (p={results['ic_pval']:.4f})")
    print(f"Monte Carlo Perm p-val : {results['mc_pvalue']:.4f} ({cfg.n_permutations:,} shuffles)")

    print("\n[5/5] Running Purged Walk-Forward CV, DSR, & Deployment Gates...")
    diag = OverfittingDiagnostics(cfg)
    folds_df, cv_summary = diag.purged_walk_forward_cv(
        strategy=strategy,
        prices=prices[list(cfg.tickers)],
        next_open_returns=next_open_returns,
    )
    dsr_report = diag.deflated_sharpe_ratio(results["net_returns"], n_trials=1)
    gates = diag.evaluate_deployment_gates(results, cv_summary, dsr_report)

    print("\nPurged Walk-Forward Folds:")
    print(folds_df.to_string(index=False))
    print(f"\nCV Summary : {cv_summary}")
    print(f"DSR Report : {dsr_report}")
    print(f"Gates      : {gates}")

    tearsheet_path = TearsheetGenerator(cfg).generate(
        results=results,
        strategy_name=f"{strategy.name}_{args.region}",
        dsr_report=dsr_report,
        output_path=args.output,
        auto_open=args.open,
    )
    print(f"\n[Done] Tearsheet saved -> {tearsheet_path}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
