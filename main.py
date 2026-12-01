"""
CLI Demo Runner for the Zero-Lookahead Quantitative Backtesting Framework
-------------------------------------------------------------------------
Runs an example multi-asset strategy (`ExampleSMACrossoverStrategy`) through:
  1. Strict Next-Open market return alignment (`fetch_next_open_returns`)
  2. Vectorized Backtest + +1-Bar Extra Delay leak stress test
  3. 1,000-trial Monte Carlo Permutation Test
  4. Purged Walk-Forward Cross-Validation & Deflated Sharpe Ratio (DSR)
  5. Institutional Deployment Gate Check & Interactive 4-panel HTML Tearsheet

Usage:
    python3 main.py
    python3 main.py --tickers SPY QQQ TLT GLD --benchmark SPY --open
"""

import argparse
import sys
from typing import List

import pandas as pd

from src.backtest.diagnostics import OverfittingDiagnostics
from src.backtest.engine import BacktestEngine
from src.backtest.tearsheet import TearsheetGenerator
from src.config import BacktestConfig
from src.data.market_data import fetch_next_open_returns
from src.strategy import ExampleSMACrossoverStrategy


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the zero-lookahead institutional backtesting demo."
    )
    parser.add_argument(
        "--tickers",
        nargs="+",
        default=["SPY", "QQQ", "TLT"],
        help="Universe tickers (default: SPY QQQ TLT).",
    )
    parser.add_argument(
        "--benchmark",
        default="SPY",
        help="Benchmark ticker (default: SPY).",
    )
    parser.add_argument(
        "--start",
        default="2016-01-01",
        help="Start date YYYY-MM-DD (default: 2016-01-01).",
    )
    parser.add_argument(
        "--end",
        default="2026-11-30",
        help="End date YYYY-MM-DD (default: 2026-11-30).",
    )
    parser.add_argument(
        "--frequency",
        default="W-FRI",
        help="Resampling decision frequency (default: W-FRI).",
    )
    parser.add_argument(
        "--tx-cost-bps",
        type=float,
        default=10.0,
        help="Transaction cost in bps per unit turnover (default: 10.0).",
    )
    parser.add_argument(
        "--output",
        default="outputs/tearsheet.html",
        help="Interactive Plotly HTML tearsheet output path.",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Open generated tearsheet in default browser.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    all_tickers: List[str] = list(dict.fromkeys(list(args.tickers) + [args.benchmark]))

    cfg = BacktestConfig(
        tickers=tuple(args.tickers),
        benchmark_ticker=args.benchmark,
        start_date=args.start,
        end_date=args.end,
        frequency=args.frequency,
        tx_cost_bps=args.tx_cost_bps,
    )
    strategy = ExampleSMACrossoverStrategy(fast_window=10, slow_window=30, vol_window=20)

    print("=" * 76)
    print(f"ZERO-LOOKAHEAD BACKTEST ENGINE — {strategy.name}")
    print("=" * 76)
    print(f"Universe: {cfg.tickers} | Benchmark: {cfg.benchmark_ticker} | Freq: {cfg.frequency}")

    print("\n[1/4] Fetching market data & aligning strict Next-Open returns...")
    prices, next_open_returns = fetch_next_open_returns(
        tickers=all_tickers,
        start_date=cfg.start_date,
        end_date=cfg.end_date,
        frequency=cfg.frequency,
    )

    print("[2/4] Generating causal target weights...")
    weights = strategy.generate_weights(prices[list(cfg.tickers)])

    print("[3/4] Running vectorized backtest (+1 bar delay stress test & 1,000x MC)...")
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

    print("\n[4/4] Running Purged Walk-Forward CV, DSR, & Deployment Gates...")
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
        strategy_name=strategy.name,
        dsr_report=dsr_report,
        output_path=args.output,
        auto_open=args.open,
    )
    print(f"\n[Done] Tearsheet saved -> {tearsheet_path}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
