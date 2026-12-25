"""Fail-closed data readiness for accounting and new decisions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DataReadiness:
    equity_prices_valid: bool
    etf_prices_valid: bool
    filings_current: bool
    rates_valid: bool
    timestamps_valid: bool
    configuration_valid: bool
    account_reconciled: bool


def execution_readiness(state: DataReadiness):
    missing = [name for name, value in vars(state).items() if value is not True]
    return {
        "ready": not missing,
        "missing": missing,
        "status": "READY" if not missing else "DATA_BLOCKED",
    }


def accounting_readiness(state: DataReadiness):
    required = {
        "equity_prices_valid": state.equity_prices_valid,
        "etf_prices_valid": state.etf_prices_valid,
        "rates_valid": state.rates_valid,
        "timestamps_valid": state.timestamps_valid,
        "configuration_valid": state.configuration_valid,
        "account_reconciled": state.account_reconciled,
    }
    missing = [name for name, value in required.items() if value is not True]
    return {"ready": not missing, "missing": missing, "status": "READY" if not missing else "DATA_BLOCKED"}


def decision_readiness(state: DataReadiness):
    return execution_readiness(state)
