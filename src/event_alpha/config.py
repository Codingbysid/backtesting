"""Frozen research configuration, universe mapping, and trial constraints for Event Alpha."""

from __future__ import annotations

from dataclasses import dataclass

from src.ccfa_v3.panel_builder import SECTOR_EQUITIES

SECTOR_TO_ETF: dict[str, str] = {
    "Energy": "XLE",
    "Financials": "XLF",
    "Technology": "XLK",
    "Healthcare": "XLV",
    "Industrials": "XLI",
    "ConsumerStaples": "XLP",
    "ConsumerDiscretionary": "XLY",
    "Utilities": "XLU",
    "Materials": "XLB",
    "RealEstate": "XLRE",
    "CommunicationServices": "XLC",
}

TICKER_TO_SECTOR: dict[str, str] = {
    ticker: sector for sector, tickers in SECTOR_EQUITIES.items() for ticker in tickers
}
EQUITY_UNIVERSE: tuple[str, ...] = tuple(TICKER_TO_SECTOR.keys())
SECTOR_ETFS: tuple[str, ...] = tuple(SECTOR_TO_ETF.values())
BENCHMARK_TICKER = "SPY"
ALL_DOWNLOAD_TICKERS: tuple[str, ...] = EQUITY_UNIVERSE + SECTOR_ETFS + (BENCHMARK_TICKER,)


@dataclass(frozen=True)
class EventAlphaConfig:
    start_date: str = "2016-01-01"
    end_date: str = "2026-12-16"
    frozen_eval_start: str = "2025-01-01"
    # Portfolio & risk constraints
    max_gross_exposure: float = 1.00
    max_position_weight: float = 0.10
    max_sector_exposure: float = 0.30
    max_concurrent_positions: int = 15
    long_only: bool = True
    # Liquidity eligibility (lagged 20d)
    min_lagged_adv_usd: float = 5_000_000.0
    min_lagged_price: float = 5.0
    # Cost assumptions (per side in bps: 15 bps/side = 30 bps round-trip baseline)
    one_way_cost_bps: float = 15.0
    cost_multipliers: tuple[float, ...] = (1.0, 1.5, 2.0)
    # Walk-forward settings
    wf_min_train_bars: int = 504
    wf_step_bars: int = 126
    wf_embargo_bars: int = 5
    # SEC EDGAR user-agent required by SEC fair access policy
    sec_user_agent: str = "EventAlphaResearch research@example.com"
