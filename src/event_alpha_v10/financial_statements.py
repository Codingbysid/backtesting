"""Point-in-time SEC XBRL fact extraction and discrete-quarter vintage normalization."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.event_alpha_v10.config import V10Config
from src.event_alpha_v10.filing_timestamps import annotate_filings_pit, facts_known_at
from src.event_alpha_v10.sec_loader import PREDECESSOR_CIKS
from src.event_alpha_v10.xbrl_normalization import (
    CONCEPT_SPECS,
    classify_flow_duration,
    discrete_quarter_flow,
    validate_unit,
    write_tag_mapping_csv,
)

# Fixed reproducible 20-issuer audit sample spanning all 11 sectors & diverse fiscal year-ends.
AUDIT_SAMPLE_20: tuple[str, ...] = (
    "AAPL", "MSFT", "NVDA",       # Technology (Sep, Jun, Jan FY)
    "WMT", "COST", "PG",          # ConsumerStaples (Jan, Aug, Jun FY)
    "AMZN", "HD", "NKE",          # ConsumerDiscretionary (Dec, Jan, May FY)
    "JNJ", "UNH",                 # Healthcare (Dec FY)
    "XOM", "CVX",                 # Energy (Dec FY)
    "CAT", "HON",                 # Industrials (Dec FY)
    "JPM",                        # Financials (excluded from S10/S12, audited for accounting)
    "NEE",                        # Utilities (Dec FY)
    "LIN",                        # Materials (Dec FY)
    "PLD",                        # RealEstate (excluded from S10/S12, audited for accounting)
    "VZ",                         # CommunicationServices (Dec FY)
)


def extract_raw_xbrl_facts(
    sec_filing_index: pd.DataFrame,
    security_master: pd.DataFrame,
    cfg: V10Config,
    trading_calendar: pd.DatetimeIndex,
) -> tuple[pd.DataFrame, dict[tuple[str, str], int]]:
    """Extract raw USD consolidated XBRL facts from cached companyfacts JSON joined with PIT filing timestamps."""
    cf_dir = cfg.sec_cache_dir / "companyfacts"
    pit_filings = annotate_filings_pit(sec_filing_index, trading_calendar)
    acc_meta = pit_filings.set_index("accession_number")[
        ["cik", "issuer_id", "ticker", "form", "is_amendment", "filing_date", "acceptance_utc",
         "known_at", "has_exact_acceptance_ts", "decision_date", "decision_close_utc",
         "execution_date", "execution_timestamp_utc"]
    ].to_dict(orient="index")

    sec_map = dict(zip(security_master["ticker"].astype(str), security_master["sector"].astype(str)))
    tag_usage: dict[tuple[str, str], int] = {}
    rows: list[dict[str, Any]] = []

    u0 = security_master.loc[security_master["data_quality"].str.startswith("U0_") & security_master["cik"].notna()].copy()
    u0 = u0.sort_values("ticker")

    for rec in u0.itertuples(index=False):
        cik = int(rec.cik)
        tk = str(rec.ticker)
        ciks_to_read = [cik] + [pc for pc in PREDECESSOR_CIKS.get(tk, ()) if pc != cik]
        for c_use in ciks_to_read:
            cf_path = cf_dir / f"CIK{c_use:010d}.json"
            if not cf_path.is_file():
                continue
            payload = json.loads(cf_path.read_text(encoding="utf-8"))
            gaap = payload.get("facts", {}).get("us-gaap", {})
            if not gaap:
                continue

            for concept, spec in CONCEPT_SPECS.items():
                for prio, tag in enumerate(spec.tags, start=1):
                    node = gaap.get(tag)
                    if not node:
                        continue
                    unit_entries = node.get("units", {}).get(spec.unit, [])
                    if not unit_entries:
                        continue
                    used_count = 0
                    for item in unit_entries:
                        acc = str(item.get("accn", "")).strip()
                        meta = acc_meta.get(acc)
                        if meta is None:
                            continue
                        if not validate_unit(spec.unit, spec.unit):
                            continue
                        val_raw = item.get("val")
                        if val_raw is None:
                            continue
                        try:
                            val = float(val_raw)
                        except (TypeError, ValueError):
                            continue
                        if not np.isfinite(val):
                            continue
                        p_end = str(item.get("end", "")).strip()
                        if not p_end:
                            continue
                        p_start = str(item.get("start", "")).strip() if item.get("start") else ""
                        dur_days = None
                        dur_kind = "INSTANT"
                        if spec.statement_type == "flow":
                            if not p_start:
                                continue
                            dur_days = (pd.Timestamp(p_end) - pd.Timestamp(p_start)).days + 1
                            dur_kind = classify_flow_duration(dur_days)
                            if dur_kind is None:
                                continue
                        fy_raw = item.get("fy")
                        fp_raw = str(item.get("fp", "")).strip().upper()
                        rows.append(
                            {
                                "cik": c_use,
                                "issuer_id": f"CIK{cik:010d}",  # Canonical stable issuer ID across reorg
                                "ticker": tk,
                                "sector": sec_map.get(tk, "Unknown"),
                                "accession_number": acc,
                                "form": meta["form"],
                                "is_amendment": bool(meta["is_amendment"]),
                                "filing_date": meta["filing_date"],
                                "acceptance_utc": meta["acceptance_utc"],
                                "known_at": meta["known_at"],
                                "has_exact_acceptance_ts": bool(meta["has_exact_acceptance_ts"]),
                                "decision_date": meta["decision_date"],
                                "execution_date": meta["execution_date"],
                                "execution_timestamp_utc": meta["execution_timestamp_utc"],
                                "concept": concept,
                                "statement_type": spec.statement_type,
                                "tag": tag,
                                "tag_priority": prio,
                                "unit": spec.unit,
                                "scope": "consolidated",
                                "period_start": p_start or p_end,
                                "period_end": p_end,
                                "dur_days": dur_days,
                                "dur_kind": dur_kind,
                                "fiscal_year_reported": int(fy_raw) if fy_raw is not None and np.isfinite(fy_raw) else -1,
                                "fiscal_period_reported": fp_raw or None,
                                "val": val,
                            }
                        )
                        used_count += 1
                    if used_count:
                        tag_usage[(concept, tag)] = tag_usage.get((concept, tag), 0) + used_count

    df = pd.DataFrame(rows)
    if not df.empty:
        # Within a single filing (accession_number) + concept + period_start + period_end + dur_kind,
        # choose highest-priority XBRL tag deterministically while preserving all distinct filing versions!
        df = df.sort_values(["issuer_id", "concept", "period_start", "period_end", "dur_kind", "known_at", "accession_number", "tag_priority"])
        df = df.drop_duplicates(
            subset=["issuer_id", "accession_number", "concept", "period_start", "period_end", "dur_kind", "unit", "scope"],
            keep="first",
        ).reset_index(drop=True)
    return df, tag_usage


def _reconstruct_single_issuer_vintage(
    facts_asof: pd.DataFrame,
    issuer_id: str,
    ticker: str,
    sector: str,
    vintage_accession: str,
    vintage_known_at: pd.Timestamp,
    vintage_decision_date: pd.Timestamp,
    vintage_exec_date: pd.Timestamp,
    vintage_exec_ts_utc: pd.Timestamp,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Build discrete-quarter table for ONE issuer at ONE historical filing vintage.

    Strict rules:
      - Balance-sheet facts are point-in-time snapshots (NEVER differenced).
      - Flow facts use discrete quarterly facts when present in the vintage;
        otherwise subtract prior cumulative YTD sharing the exact same period_start (within 5 days).
      - Missing facts stay NaN (never imputed).
    """
    recon_stats = {"annual_checked": 0, "annual_matched_1pct": 0}
    if facts_asof.empty:
        return [], recon_stats

    # Latest known value per (concept, period_start, period_end, dur_kind) using highest tag priority on ties
    f_dedup = (
        facts_asof.sort_values(["known_at", "accession_number", "tag_priority"])
        .drop_duplicates(["concept", "period_start", "period_end", "dur_kind"], keep="last")
    )

    # Identify all unique period_end dates reported for balance or flow concepts
    period_ends = sorted(f_dedup["period_end"].unique())
    # Keep only recent ~12 quarter ends for speed (we only need up to 6 consecutive quarters + 4Q lag = ~8)
    period_ends = period_ends[-12:]
    end_set = set(period_ends)
    f_sub = f_dedup.loc[f_dedup["period_end"].isin(end_set)]

    # Index flow observations by (concept, dur_kind)
    flow_map: dict[tuple[str, str], dict[tuple[str, str], tuple[float, pd.Timestamp]]] = {}
    bal_map: dict[tuple[str, str], tuple[float, pd.Timestamp]] = {}

    for rec in f_sub.itertuples(index=False):
        k_ts = pd.Timestamp(rec.known_at)
        if rec.statement_type == "balance":
            bal_map[(rec.concept, rec.period_end)] = (float(rec.val), k_ts)
        else:
            key = (rec.concept, rec.dur_kind)
            flow_map.setdefault(key, {})[(rec.period_start, rec.period_end)] = (float(rec.val), k_ts)

    # Infer consistent period_end -> (quarter_idx) grid using only period_end spacing
    # Keep period_ends separated by >= 70 days (drops stray non-quarter dates)
    q_ends: list[str] = []
    for pe in period_ends:
        pe_ts = pd.Timestamp(pe)
        if not q_ends or (pe_ts - pd.Timestamp(q_ends[-1])).days >= 70:
            q_ends.append(pe)
        else:
            # Replace with later date if it has more concept coverage
            n_prev = int((f_sub["period_end"] == q_ends[-1]).sum())
            n_cur = int((f_sub["period_end"] == pe).sum())
            if n_cur > n_prev:
                q_ends[-1] = pe

    def _find_by_start_before(
        bucket: dict[tuple[str, str], tuple[float, pd.Timestamp]],
        p_start: str,
        p_end: str,
    ) -> tuple[float, pd.Timestamp] | None:
        ps_ts = pd.Timestamp(p_start)
        pe_ts = pd.Timestamp(p_end)
        best: tuple[int, float, pd.Timestamp] | None = None
        for (bs, be), (bval, bk) in bucket.items():
            if be >= p_end:
                continue
            if abs((pd.Timestamp(bs) - ps_ts).days) <= 7:
                gap = (pe_ts - pd.Timestamp(be)).days
                if 70 <= gap <= 115:
                    if best is None or gap < best[0]:
                        best = (gap, bval, bk)
        return (best[1], best[2]) if best is not None else None

    def _resolve_flow(concept: str, pe: str) -> tuple[float, pd.Timestamp | None, str]:
        # 1. Prefer direct discrete quarter (Q)
        q_bucket = flow_map.get((concept, "Q"), {})
        q_hits = [(ps, v, k) for (ps, e), (v, k) in q_bucket.items() if e == pe]
        if q_hits:
            q_hits.sort(key=lambda x: x[2], reverse=True)
            return q_hits[0][1], q_hits[0][2], "discrete"

        # 2. Check FY (annual) - YTD3 (Q4 reconstruction)
        fy_bucket = flow_map.get((concept, "FY"), {})
        ytd3_bucket = flow_map.get((concept, "YTD3"), {})
        for (ps, e), (fy_val, fy_k) in fy_bucket.items():
            if e != pe:
                continue
            prior = _find_by_start_before(ytd3_bucket, ps, pe)
            if prior is not None:
                val = discrete_quarter_flow(fy_val, prior[0], fiscal_quarter=4, is_discrete=False)
                if np.isfinite(val):
                    return val, max(fy_k, prior[1]), "fy_minus_ytd3"

        # 3. Check YTD3 - YTD2 (Q3 reconstruction)
        ytd2_bucket = flow_map.get((concept, "YTD2"), {})
        for (ps, e), (y3_val, y3_k) in ytd3_bucket.items():
            if e != pe:
                continue
            prior = _find_by_start_before(ytd2_bucket, ps, pe)
            if prior is not None:
                val = discrete_quarter_flow(y3_val, prior[0], fiscal_quarter=3, is_discrete=False)
                if np.isfinite(val):
                    return val, max(y3_k, prior[1]), "ytd3_minus_ytd2"

        # 4. Check YTD2 - Q1 (Q2 reconstruction)
        for (ps, e), (y2_val, y2_k) in ytd2_bucket.items():
            if e != pe:
                continue
            prior = _find_by_start_before(q_bucket, ps, pe)
            if prior is not None:
                val = discrete_quarter_flow(y2_val, prior[0], fiscal_quarter=2, is_discrete=False)
                if np.isfinite(val):
                    return val, max(y2_k, prior[1]), "ytd2_minus_q1"

        return np.nan, None, "missing"

    # Build discrete quarter records for this vintage
    q_rows: list[dict[str, Any]] = []
    flow_concepts = [c for c, sp in CONCEPT_SPECS.items() if sp.statement_type == "flow"]
    bal_concepts = [c for c, sp in CONCEPT_SPECS.items() if sp.statement_type == "balance"]

    for pe in q_ends:
        row: dict[str, Any] = {
            "issuer_id": issuer_id,
            "ticker": ticker,
            "sector": sector,
            "vintage_accession": vintage_accession,
            "vintage_known_at": vintage_known_at,
            "decision_date": vintage_decision_date,
            "execution_date": vintage_exec_date,
            "execution_timestamp_utc": vintage_exec_ts_utc,
            "period_end": pe,
        }
        max_k = vintage_known_at
        for c in flow_concepts:
            val, fk, method = _resolve_flow(c, pe)
            row[c] = val
            row[f"{c}_method"] = method
            if fk is not None and pd.notna(fk) and fk > max_k:
                max_k = fk
        for c in bal_concepts:
            hit = bal_map.get((c, pe))
            row[c] = hit[0] if hit is not None else np.nan
            if hit is not None and hit[1] > max_k:
                max_k = hit[1]
        row["max_fact_known_at"] = max_k
        q_rows.append(row)

    # Reconciliation check: for any annual FY fact (revenue, net_income, operating_cash_flow),
    # compare sum of the 4 discrete quarters ending at pe to the reported FY total.
    if len(q_rows) >= 4:
        q_by_pe = {r["period_end"]: r for r in q_rows}
        for c in ("net_income", "operating_cash_flow", "revenue"):
            fy_bucket = flow_map.get((c, "FY"), {})
            for (ps, pe), (fy_val, _) in fy_bucket.items():
                if pe not in q_by_pe or not np.isfinite(fy_val) or abs(fy_val) < 1e3:
                    continue
                idx_end = q_ends.index(pe)
                if idx_end < 3:
                    continue
                window_pes = q_ends[idx_end - 3 : idx_end + 1]
                # Ensure consecutive fiscal quarters (~365d total span)
                if (pd.Timestamp(window_pes[-1]) - pd.Timestamp(window_pes[0])).days > 310:
                    continue
                vals = [q_by_pe[wp][c] for wp in window_pes]
                if all(np.isfinite(v) for v in vals):
                    recon_stats["annual_checked"] += 1
                    rel_err = abs(sum(vals) - fy_val) / max(abs(fy_val), 1.0)
                    if rel_err <= 0.01:
                        recon_stats["annual_matched_1pct"] += 1

    return q_rows, recon_stats


def build_pit_quarterly_snapshots(
    raw_facts: pd.DataFrame,
    sec_filing_index: pd.DataFrame,
    trading_calendar: pd.DatetimeIndex,
    cfg: V10Config,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Build point-in-time issuer snapshot panel (one row per filing vintage) WITHOUT future restatements.

    Returns `(snapshots_df, coverage_df, recon_df)`.
    Each row in `snapshots_df` contains the issuer's latest discrete-quarter fundamentals
    at `vintage_known_at`: lags `q0` (most recent), `q1`, `q2`, `q3`, `q4`, `q5`, plus `ttm_ni`,
    `ttm_cfo`, `assets_q0`, `assets_q4`, `ar_q0`, `ar_q4`, `inv_q0`, `inv_q4`, `rev_q0`, `rev_q1`,
    `rev_q4`, `rev_q5`, `oi_q0`, `oi_q4`, and exact `statement_age_days` & `feature_facts_known_at`.
    """
    pit_filings = annotate_filings_pit(sec_filing_index, trading_calendar)
    pit_filings = pit_filings.dropna(subset=["known_at", "decision_date", "execution_date"]).copy()
    # Map predecessor CIK filings to canonical ticker issuer_id for continuous vintage chains
    canon_iid = dict(zip(pit_filings.loc[pit_filings["ticker"].notna(), "ticker"], pit_filings["issuer_id"]))
    # Prefer the security_master's canonical issuer_id (stored on raw_facts)
    raw_canon = dict(zip(raw_facts["ticker"], raw_facts["issuer_id"]))
    pit_filings["issuer_id"] = pit_filings["ticker"].map(raw_canon).fillna(pit_filings["issuer_id"])
    pit_filings = pit_filings.sort_values(["issuer_id", "known_at", "accession_number"])

    snap_rows: list[dict[str, Any]] = []
    recon_rows: list[dict[str, Any]] = []
    cov_rows: list[dict[str, Any]] = []

    raw_by_issuer = {iid: grp.sort_values(["known_at", "accession_number", "tag_priority"]) for iid, grp in raw_facts.groupby("issuer_id")}
    eval_start = pd.Timestamp(cfg.eval_start)

    for issuer_id, f_grp in pit_filings.groupby("issuer_id"):
        if issuer_id not in raw_by_issuer:
            continue
        issuer_facts = raw_by_issuer[issuer_id]
        ticker = str(f_grp.iloc[0]["ticker"])
        sector = str(issuer_facts.iloc[0]["sector"])
        issuer_checked = 0
        issuer_matched = 0
        issuer_snaps = 0
        last_q_table: list[dict[str, Any]] = []

        # Process each filing vintage strictly causally in known_at order
        for fil in f_grp.itertuples(index=False):
            v_known = pd.Timestamp(fil.known_at)
            v_dec = pd.Timestamp(fil.decision_date)
            v_exec = pd.Timestamp(fil.execution_date)
            v_exec_ts = pd.Timestamp(fil.execution_timestamp_utc)
            # Only need full snapshot computation for vintages observable from 2015-07-01 onward
            # (pre-2016 vintages seed the cross-section entering 2016-01-04).
            if v_dec < pd.Timestamp("2015-06-01"):
                continue

            sub_facts = issuer_facts.loc[issuer_facts["known_at"].le(v_known)]
            if sub_facts.empty:
                continue

            q_rows, r_stat = _reconstruct_single_issuer_vintage(
                sub_facts,
                issuer_id=str(issuer_id),
                ticker=ticker,
                sector=sector,
                vintage_accession=str(fil.accession_number),
                vintage_known_at=v_known,
                vintage_decision_date=v_dec,
                vintage_exec_date=v_exec,
                vintage_exec_ts_utc=v_exec_ts,
            )
            issuer_checked += r_stat["annual_checked"]
            issuer_matched += r_stat["annual_matched_1pct"]
            last_q_table = q_rows
            if not q_rows:
                continue

            # Extract consecutive latest quarter ends (working backward from latest period_end)
            # Strict check: consecutive quarters must be separated by 70..115 calendar days.
            latest = q_rows[-1]
            chain = [latest]
            for prev_row in reversed(q_rows[:-1]):
                gap = (pd.Timestamp(chain[-1]["period_end"]) - pd.Timestamp(prev_row["period_end"])).days
                if 70 <= gap <= 115:
                    chain.append(prev_row)
                if len(chain) == 6:
                    break

            def _get(idx: int, col: str) -> float:
                return float(chain[idx][col]) if idx < len(chain) and np.isfinite(chain[idx].get(col, np.nan)) else np.nan

            ni_4 = [_get(k, "net_income") for k in range(4)]
            cfo_4 = [_get(k, "operating_cash_flow") for k in range(4)]
            ttm_ni = float(sum(ni_4)) if len(chain) >= 4 and all(np.isfinite(x) for x in ni_4) else np.nan
            ttm_cfo = float(sum(cfo_4)) if len(chain) >= 4 and all(np.isfinite(x) for x in cfo_4) else np.nan

            latest_pe = pd.Timestamp(latest["period_end"])
            stmt_age = int((v_dec - latest_pe).days)
            max_fk = max(pd.Timestamp(c["max_fact_known_at"]) for c in chain[:4])
            if max_fk > v_known:
                max_fk = v_known

            snap_rows.append(
                {
                    "issuer_id": str(issuer_id),
                    "ticker": ticker,
                    "sector": sector,
                    "accession_number": str(fil.accession_number),
                    "form": str(fil.form),
                    "is_amendment": bool(fil.is_amendment),
                    "known_at": v_known,
                    "facts_known_at": max_fk,
                    "decision_date": v_dec,
                    "execution_date": v_exec,
                    "execution_timestamp_utc": v_exec_ts,
                    "period_end": latest_pe,
                    "statement_age_days": stmt_age,
                    "n_consec_quarters": len(chain),
                    "ttm_ni": ttm_ni,
                    "ttm_cfo": ttm_cfo,
                    "assets_q0": _get(0, "total_assets"),
                    "assets_q4": _get(4, "total_assets"),
                    "rev_q0": _get(0, "revenue"),
                    "rev_q1": _get(1, "revenue"),
                    "rev_q4": _get(4, "revenue"),
                    "rev_q5": _get(5, "revenue"),
                    "oi_q0": _get(0, "operating_income"),
                    "oi_q4": _get(4, "operating_income"),
                    "ar_q0": _get(0, "accounts_receivable"),
                    "ar_q4": _get(4, "accounts_receivable"),
                    "inv_q0": _get(0, "inventory"),
                    "inv_q4": _get(4, "inventory"),
                    "ap_q0": _get(0, "accounts_payable"),
                    "eq_q0": _get(0, "shareholders_equity"),
                    "capex_q0": _get(0, "capex"),
                    "cash_q0": _get(0, "cash_equivalents"),
                }
            )
            issuer_snaps += 1

        pct_match = round(100.0 * issuer_matched / issuer_checked, 1) if issuer_checked else np.nan
        last_df = pd.DataFrame(last_q_table) if last_q_table else pd.DataFrame()
        cov_rows.append(
            {
                "issuer_id": str(issuer_id),
                "ticker": ticker,
                "sector": sector,
                "n_vintages": issuer_snaps,
                "raw_fact_rows": int(len(issuer_facts)),
                "annual_recon_checks": issuer_checked,
                "annual_recon_match_1pct": issuer_matched,
                "annual_recon_pct": pct_match,
                "has_inventory_latest": bool(not last_df.empty and last_df["inventory"].notna().any()),
                "has_ar_latest": bool(not last_df.empty and last_df["accounts_receivable"].notna().any()),
                "has_oi_latest": bool(not last_df.empty and last_df["operating_income"].notna().any()),
                "has_cfo_latest": bool(not last_df.empty and last_df["operating_cash_flow"].notna().any()),
                "in_audit_sample_20": ticker in AUDIT_SAMPLE_20,
            }
        )
        if ticker in AUDIT_SAMPLE_20:
            recon_rows.append(
                {
                    "ticker": ticker,
                    "sector": sector,
                    "vintages": issuer_snaps,
                    "annual_checks": issuer_checked,
                    "matched_1pct": issuer_matched,
                    "match_pct": pct_match,
                    "latest_period_end": last_q_table[-1]["period_end"] if last_q_table else None,
                    "latest_rev_method": last_q_table[-1].get("revenue_method") if last_q_table else None,
                    "latest_cfo_method": last_q_table[-1].get("operating_cash_flow_method") if last_q_table else None,
                }
            )

    snaps = pd.DataFrame(snap_rows)
    if not snaps.empty:
        snaps = snaps.sort_values(["decision_date", "known_at", "issuer_id", "accession_number"]).reset_index(drop=True)
        # Verify PIT invariant strictly
        bad = (pd.to_datetime(snaps["known_at"], utc=True) >= pd.to_datetime(snaps["execution_timestamp_utc"], utc=True)).sum()
        if bad > 0:
            raise AssertionError(f"Point-in-time violation on {bad} snapshots (known_at >= execution_timestamp_utc)")
    return snaps, pd.DataFrame(cov_rows), pd.DataFrame(recon_rows)


def write_normalization_reports(
    snapshots: pd.DataFrame,
    cov_df: pd.DataFrame,
    recon_df: pd.DataFrame,
    tag_usage: dict[tuple[str, str], int],
    report_dir: Path,
) -> None:
    """Write XBRL_TAG_MAPPING.csv, FINANCIAL_DATA_COVERAGE.csv, ACCOUNTING_NORMALIZATION.md, POINT_IN_TIME_AUDIT.md."""
    report_dir.mkdir(parents=True, exist_ok=True)
    write_tag_mapping_csv(report_dir / "XBRL_TAG_MAPPING.csv", tag_usage)
    cov_df.to_csv(report_dir / "FINANCIAL_DATA_COVERAGE.csv", index=False)

    tot_chk = int(cov_df["annual_recon_checks"].sum()) if not cov_df.empty else 0
    tot_ok = int(cov_df["annual_recon_match_1pct"].sum()) if not cov_df.empty else 0
    pct_ok = (100.0 * tot_ok / tot_chk) if tot_chk else 0.0

    norm_lines = [
        "# Event Alpha V10 — Accounting Normalization Report",
        "",
        f"- Issuers normalized: `{len(cov_df)}`",
        f"- Point-in-time filing vintages created (`2015-06` onward): `{len(snapshots)}`",
        f"- Annual Q1–Q4 sum reconciliation checks (`revenue`, `net_income`, `operating_cash_flow`): `{tot_ok}/{tot_chk}` (`{pct_ok:.1f}%` within `1.0%` tolerance)",
        f"- Issuers with operating cash flow coverage: `{int(cov_df['has_cfo_latest'].sum())}/{len(cov_df)}`",
        f"- Issuers with operating income coverage: `{int(cov_df['has_oi_latest'].sum())}/{len(cov_df)}`",
        f"- Issuers with receivables coverage: `{int(cov_df['has_ar_latest'].sum())}/{len(cov_df)}`",
        f"- Issuers with inventory coverage (never zero-filled): `{int(cov_df['has_inventory_latest'].sum())}/{len(cov_df)}`",
        "",
        "## Fixed 20-Issuer Manual-Inspection Audit Sample",
        "",
        "```",
        recon_df.to_string(index=False) if not recon_df.empty else "(empty)",
        "```",
        "",
        "## Normalization Rules Enforced",
        "",
        "- Original filing versions are preserved in immutable raw caches; later amendments (`10-K/A`, `10-Q/A`) create new vintages observable ONLY at the amendment's `known_at` timestamp.",
        "- Balance-sheet facts (`total_assets`, `accounts_receivable`, `inventory`, etc.) are point-in-time snapshots and are NEVER differenced.",
        "- Flow facts prefer discrete quarterly observations (`70–115` days) and otherwise apply exact cumulative YTD subtraction sharing the same `period_start` (`±7` days) and fiscal year.",
        "- 52-week and 53-week fiscal calendars are supported conservatively via duration ranges (`70–115`, `160–205`, `250–295`, `340–395` days).",
        "- Non-USD units and non-finite numbers are rejected; missing inventory and missing quarters remain `NaN`.",
        "",
    ]
    (report_dir / "ACCOUNTING_NORMALIZATION.md").write_text("\n".join(norm_lines), encoding="utf-8")

    if not snapshots.empty:
        lags = (pd.to_datetime(snapshots["decision_date"]) - pd.to_datetime(snapshots["period_end"])).dt.days
        exact_pct = 100.0 * float((snapshots["known_at"] < snapshots["execution_timestamp_utc"]).mean())
        n_amend = int(snapshots["is_amendment"].sum())
    else:
        lags = pd.Series(dtype=float)
        exact_pct = 0.0
        n_amend = 0

    pit_lines = [
        "# Event Alpha V10 — Point-in-Time Availability Audit",
        "",
        f"- Snapshots checked: `{len(snapshots)}`",
        f"- Snapshots satisfying `known_at < execution_timestamp_utc`: `{exact_pct:.2f}%`",
        f"- Amendment vintages (`10-K/A`, `10-Q/A`) tracked separately: `{n_amend}`",
        f"- Filing lag (`decision_date - period_end`): median `{float(lags.median()):.1f}` days, p90 `{float(lags.quantile(0.90)):.1f}` days, max `{float(lags.max()):.0f}` days" if not lags.empty else "- Filing lag: N/A",
        "",
        "## Timing Rule (Frozen)",
        "",
        "- Availability timestamp `known_at` uses exact SEC `acceptanceDateTime` converted to UTC when available, and conservatively `23:59:59 ET` on `filing_date` when missing.",
        "- One full completed XNYS trading session is enforced between `known_at` and earliest execution (`09:30 ET` next open).",
        "- Early-close sessions (`13:00 ET`) and Daylight Saving Time transitions (`America/New_York`) are handled explicitly.",
        "- Accounting `period_end` is NEVER used as information availability date.",
        "",
    ]
    (report_dir / "POINT_IN_TIME_AUDIT.md").write_text("\n".join(pit_lines), encoding="utf-8")
