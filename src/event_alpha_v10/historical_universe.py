"""Historical universe classifications (U0, U1, U2) and survivorship audit."""

from __future__ import annotations

from pathlib import Path

import pandas as pd


def members_at(security_master: pd.DataFrame, asof_timestamp: str | pd.Timestamp) -> set[str]:
    """Return stable issuer_ids strictly effective AND known at asof_timestamp."""
    t = pd.Timestamp(asof_timestamp)
    if t.tzinfo is None:
        t = t.tz_localize("UTC")
    else:
        t = t.tz_convert("UTC")

    eff_from = pd.to_datetime(security_master["membership_effective_from"], utc=True, errors="coerce")
    eff_to = pd.to_datetime(security_master["membership_effective_to"], utc=True, errors="coerce")
    known = pd.to_datetime(security_master["membership_known_at"], utc=True, errors="coerce")

    is_eff = eff_from.notna() & eff_from.le(t) & (eff_to.isna() | eff_to.gt(t))
    is_known = known.notna() & known.le(t)
    return set(security_master.loc[is_eff & is_known, "issuer_id"].astype(str))


def classify_universes(security_master: pd.DataFrame) -> dict[str, dict]:
    """Classify U0 (survivor), U1 (date-added filtered survivor), and U2 (full PIT)."""
    u0_rows = security_master.loc[security_master["data_quality"].str.startswith("U0_")]
    rem_rows = security_master.loc[security_master["data_quality"].eq("REMOVED_MISSING_PRICE_AND_DELISTING")]
    n_rem_with_proceeds = int(rem_rows["delisting_proceeds"].notna().sum())
    n_rem_with_cik = int(rem_rows["cik"].notna().sum())
    u2_ready = len(rem_rows) > 0 and n_rem_with_proceeds == len(rem_rows)

    return {
        "U0": {
            "name": "Existing 121-name survivor universe",
            "status": "SURVIVOR_UNIVERSE",
            "issuers": int(len(u0_rows)),
            "sparse_ohlcv_issuers": int(u0_rows["data_quality"].eq("U0_SPARSE_OHLCV").sum()),
            "description": "Balanced 11-sector x 11-name liquid survivor list; contains survivorship and hindsight-selection bias.",
        },
        "U1": {
            "name": "Date-added filtered survivor universe",
            "status": "PARTIAL_POINT_IN_TIME",
            "issuers": int(len(u0_rows)),
            "issuers_with_date_added": int(u0_rows["membership_effective_from"].notna().sum()),
            "description": "Removes events prior to documented index addition dates inside U0; does NOT restore removed/delisted constituents.",
        },
        "U2": {
            "name": "Historical point-in-time S&P 500 universe",
            "status": "AVAILABLE" if u2_ready else "DATA_BLOCKED",
            "removed_issuers_documented": int(len(rem_rows)),
            "removed_with_cik": n_rem_with_cik,
            "removed_with_delisting_proceeds": n_rem_with_proceeds,
            "removed_missing_delisting_proceeds": int(len(rem_rows) - n_rem_with_proceeds),
            "description": (
                "Full PIT reconstruction requires licensed prices, corporate actions, and delisting proceeds "
                "for former constituents removed during 2016–2026. Without those inputs, U2 is DATA_BLOCKED."
            ),
        },
    }


def annual_coverage_table(security_master: pd.DataFrame, start_year: int = 2016, end_year: int = 2026) -> pd.DataFrame:
    """Build annual universe coverage diagnostics across U0, U1, and documented removals."""
    u0_rows = security_master.loc[security_master["data_quality"].str.startswith("U0_")]
    rem_rows = security_master.loc[security_master["data_quality"].eq("REMOVED_MISSING_PRICE_AND_DELISTING")]
    rem_to = pd.to_datetime(rem_rows["membership_effective_to"], utc=True, errors="coerce")

    rows = []
    for yr in range(start_year, end_year + 1):
        asof = pd.Timestamp(f"{yr}-06-30T23:59:59Z")
        u1_active = len(members_at(u0_rows, asof))
        rem_in_yr = int((rem_to.dt.year == yr).sum())
        rem_missing_cik = int(((rem_to.dt.year == yr) & rem_rows["cik"].isna()).sum())
        rem_missing_delist = int(((rem_to.dt.year == yr) & rem_rows["delisting_proceeds"].isna()).sum())
        rows.append(
            {
                "year": yr,
                "u0_total": int(len(u0_rows)),
                "u0_sparse_ohlcv": int(u0_rows["data_quality"].eq("U0_SPARSE_OHLCV").sum()),
                "u1_eligible_midyear": u1_active,
                "u1_excluded_pre_addition": int(len(u0_rows) - u1_active),
                "u0_missing_cik": int(u0_rows["cik"].isna().sum()),
                "u0_missing_date_added": int(u0_rows["membership_effective_from"].isna().sum()),
                "removed_sp500_in_year": rem_in_yr,
                "removed_unresolved_cik": rem_missing_cik,
                "removed_missing_delisting_proceeds": rem_missing_delist,
            }
        )
    return pd.DataFrame(rows)


def write_survivorship_audit(
    security_master: pd.DataFrame,
    cov_csv_path: Path,
    audit_md_path: Path,
) -> tuple[pd.DataFrame, dict]:
    """Save SECURITY_MASTER_COVERAGE.csv and SURVIVORSHIP_AUDIT.md."""
    cov_csv_path.parent.mkdir(parents=True, exist_ok=True)
    audit_md_path.parent.mkdir(parents=True, exist_ok=True)
    classes = classify_universes(security_master)
    cov_df = annual_coverage_table(security_master)
    cov_df.to_csv(cov_csv_path, index=False)

    u2 = classes["U2"]
    lines = [
        "# Event Alpha V10 — Survivorship & Historical Universe Audit",
        "",
        f"**Full Historical Point-in-Time Universe (`U2`) Status:** `{u2['status']}`",
        "",
        "## Universe Classifications",
        "",
        f"- **U0 (`{classes['U0']['status']}`):** {classes['U0']['issuers']} names ({classes['U0']['sparse_ohlcv_issuers']} with sparse OHLCV coverage: `AVB`, `EQR`, `EA`). {classes['U0']['description']}",
        f"- **U1 (`{classes['U1']['status']}`):** {classes['U1']['issuers']} U0 names filtered by documented addition date ({classes['U1']['issuers_with_date_added']} have `date_added`). **U1 is NOT an unbiased point-in-time universe.**",
        f"- **U2 (`{u2['status']}`):** {u2['removed_issuers_documented']} former S&P 500 removals documented from cached Wikipedia changes (`2016–2026`); {u2['removed_with_cik']} matched to CIK, {u2['removed_with_delisting_proceeds']} have verified delisting proceeds, and {u2['removed_missing_delisting_proceeds']} lack delisting proceeds and historical prices. Zero delisting returns are NEVER fabricated.",
        "",
        "## Annual Coverage Summary",
        "",
        "```",
        cov_df.to_string(index=False),
        "```",
        "",
        "## Methodological Safeguards",
        "",
        "- Removed companies are NOT assumed to stop trading on their S&P 500 index-removal date.",
        "- Delisting proceeds remain `NaN` where authoritative vendor/filing proceeds are absent.",
        "- Future index additions are never applied prior to `membership_effective_from` and `membership_known_at`.",
        "- All `U0` and `U1` results are explicitly labeled retrospective sensitivity research.",
        "",
    ]
    audit_md_path.write_text("\n".join(lines), encoding="utf-8")
    return cov_df, classes
