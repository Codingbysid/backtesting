"""XBRL tag priority mapping, unit guards, and discrete-quarter accounting helpers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class ConceptSpec:
    concept: str
    statement_type: str  # "flow" or "balance"
    unit: str
    tags: tuple[str, ...]
    economic_notes: str


# Explicit, audited US-GAAP tag priority order. Non-interchangeable financial concepts are NOT mixed.
CONCEPT_SPECS: dict[str, ConceptSpec] = {
    "net_income": ConceptSpec(
        concept="net_income",
        statement_type="flow",
        unit="USD",
        tags=("NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"),
        economic_notes="Consolidated net income attributable to common/parent; excludes comprehensive income.",
    ),
    "operating_cash_flow": ConceptSpec(
        concept="operating_cash_flow",
        statement_type="flow",
        unit="USD",
        tags=("NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
        economic_notes="Cash flow from operating activities (GAAP direct/indirect).",
    ),
    "revenue": ConceptSpec(
        concept="revenue",
        statement_type="flow",
        unit="USD",
        tags=(
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
            "Revenues",
            "SalesRevenueNet",
            "SalesRevenueGoodsNet",
            "SalesRevenueServicesNet",
            "RegulatedAndUnregulatedOperatingRevenue",
            "OilAndGasRevenue",
            "ElectricUtilityRevenue",
        ),
        economic_notes="Operating top-line revenue; ASC 606 tags prioritized post-2018 with pre-2018 SalesRevenueNet continuity. Bank net interest income excluded.",
    ),
    "operating_income": ConceptSpec(
        concept="operating_income",
        statement_type="flow",
        unit="USD",
        tags=("OperatingIncomeLoss",),
        economic_notes="Operating income before interest and taxes; not substituted with EBITDA or net income.",
    ),
    "total_assets": ConceptSpec(
        concept="total_assets",
        statement_type="balance",
        unit="USD",
        tags=("Assets",),
        economic_notes="Point-in-time total consolidated assets.",
    ),
    "current_assets": ConceptSpec(
        concept="current_assets",
        statement_type="balance",
        unit="USD",
        tags=("AssetsCurrent",),
        economic_notes="Point-in-time total current assets (typically absent for banks).",
    ),
    "current_liabilities": ConceptSpec(
        concept="current_liabilities",
        statement_type="balance",
        unit="USD",
        tags=("LiabilitiesCurrent",),
        economic_notes="Point-in-time total current liabilities (typically absent for banks).",
    ),
    "cash_equivalents": ConceptSpec(
        concept="cash_equivalents",
        statement_type="balance",
        unit="USD",
        tags=("CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"),
        economic_notes="Unrestricted cash and equivalents prioritized over restricted-cash inclusive tag.",
    ),
    "accounts_receivable": ConceptSpec(
        concept="accounts_receivable",
        statement_type="balance",
        unit="USD",
        tags=("AccountsReceivableNetCurrent", "ReceivablesNetCurrent", "AccountsNotesAndLoansReceivableNetCurrent"),
        economic_notes="Net current trade receivables; bank loans are NOT mapped as operating receivables for S12.",
    ),
    "inventory": ConceptSpec(
        concept="inventory",
        statement_type="balance",
        unit="USD",
        tags=("InventoryNet", "InventoryFinishedGoodsNetOfReserves", "Inventories"),
        economic_notes="Net carrying inventory; missing inventory is kept NaN and NEVER filled with zero.",
    ),
    "accounts_payable": ConceptSpec(
        concept="accounts_payable",
        statement_type="balance",
        unit="USD",
        tags=("AccountsPayableCurrent", "AccountsPayableAndAccruedLiabilitiesCurrent"),
        economic_notes="Current trade accounts payable.",
    ),
    "short_term_debt": ConceptSpec(
        concept="short_term_debt",
        statement_type="balance",
        unit="USD",
        tags=("ShortTermBorrowings", "DebtCurrent", "LongTermDebtCurrent", "CommercialPaper"),
        economic_notes="Short-term borrowings / current debt maturities.",
    ),
    "long_term_debt": ConceptSpec(
        concept="long_term_debt",
        statement_type="balance",
        unit="USD",
        tags=("LongTermDebtNoncurrent", "LongTermDebt", "LongTermDebtAndCapitalLeaseObligations"),
        economic_notes="Long-term debt obligations.",
    ),
    "capex": ConceptSpec(
        concept="capex",
        statement_type="flow",
        unit="USD",
        tags=("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"),
        economic_notes="Cash capital expenditures on PP&E / productive assets.",
    ),
    "shareholders_equity": ConceptSpec(
        concept="shareholders_equity",
        statement_type="balance",
        unit="USD",
        tags=("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
        economic_notes="Total stockholders' equity attributable to parent prioritized.",
    ),
}


def classify_flow_duration(days: int) -> str | None:
    """Classify a flow fact duration in calendar days (supports 52-week and 53-week fiscal years)."""
    if 70 <= days <= 115:
        return "Q"
    if 160 <= days <= 205:
        return "YTD2"
    if 250 <= days <= 295:
        return "YTD3"
    if 340 <= days <= 395:
        return "FY"
    return None


def discrete_quarter_flow(
    current_value,
    previous_ytd=None,
    fiscal_quarter=None,
    is_discrete=False,
):
    """Exact starter discrete-quarter flow conversion with strict missing-data handling."""
    if fiscal_quarter not in (1, 2, 3, 4):
        raise ValueError("Invalid fiscal quarter")
    if current_value is None or not np.isfinite(current_value):
        return np.nan
    if is_discrete or fiscal_quarter == 1:
        return float(current_value)
    if previous_ytd is None or not np.isfinite(previous_ytd):
        return np.nan
    return float(current_value - previous_ytd)


def safe_ratio(numerator, denominator):
    """Safe numeric division returning NaN for non-finite inputs or near-zero denominators."""
    if numerator is None or denominator is None:
        return np.nan
    if not np.isfinite(numerator):
        return np.nan
    if not np.isfinite(denominator):
        return np.nan
    if abs(denominator) < 1e-12:
        return np.nan
    return float(numerator / denominator)


def trailing_four_quarters(frame: pd.DataFrame, column: str) -> float:
    """Sum exactly 4 consecutive fiscal quarters without imputing missing values."""
    if len(frame) != 4:
        return np.nan
    if frame[column].isna().any():
        return np.nan
    quarter_ids = (frame["fiscal_year"] * 4 + frame["fiscal_quarter"]).to_numpy()
    if not np.all(np.diff(quarter_ids) == 1):
        return np.nan
    return float(frame[column].sum())


def validate_unit(unit: str, expected_unit: str = "USD") -> bool:
    return str(unit).strip().upper() == str(expected_unit).strip().upper()


def write_tag_mapping_csv(path: Path, tag_usage: dict[tuple[str, str], int] | None = None) -> pd.DataFrame:
    """Export XBRL_TAG_MAPPING.csv documenting every supported tag and empirical issuer usage."""
    usage = tag_usage or {}
    rows = []
    for concept, spec in CONCEPT_SPECS.items():
        for prio, tag in enumerate(spec.tags, start=1):
            rows.append(
                {
                    "concept": concept,
                    "statement_type": spec.statement_type,
                    "unit": spec.unit,
                    "priority": prio,
                    "xbrl_tag": tag,
                    "fact_rows_observed": int(usage.get((concept, tag), 0)),
                    "economic_notes": spec.economic_notes,
                }
            )
    df = pd.DataFrame(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    return df
