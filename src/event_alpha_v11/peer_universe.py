"""V11 expanded fundamental peer universe (U3) using SEC EDGAR public filings.

U3 includes historically available issuer financial statements from:
  - Existing 121 U0 issuers (reused from outputs/event_v10/pit_snapshots.parquet)
  - 106 CIK-mapped former S&P 500 removals from outputs/event_v10/security_master.parquet

EXPLICIT DISCLOSURE: Former-constituent identification derives from a cached Wikipedia
removal table assembled ex-post. Therefore U3 is an EX-POST SELECTED PEER SENSITIVITY
UNIVERSE, NOT a complete unbiased historical issuer population, and U3 issuers are NEVER
automatically tradable. Historical SEC `sic` is used for operating-industry mapping.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.event_alpha.signals import EventCandidate
from src.event_alpha_v10.config import EXCLUDED_SECTORS_ACCRUAL_WC, V10Config
from src.event_alpha_v10.filing_timestamps import build_xnys_calendar
from src.event_alpha_v10.financial_statements import (
    build_pit_quarterly_snapshots,
    extract_raw_xbrl_facts,
)
from src.event_alpha_v10.sec_loader import _RateLimitedSession, _extract_filings_from_record, _load_or_fetch_json
from src.event_alpha_v10.working_capital import working_capital_features
from src.event_alpha_v10.config import resolve_sec_user_agent


def sic_to_sector(sic_code: object) -> str:
    """Deterministic coarse mapping from historical SEC 4-digit SIC to GICS-like sector."""
    try:
        sic = int(str(sic_code).strip())
    except (TypeError, ValueError):
        return "Unknown"
    if 1000 <= sic <= 1499:
        return "Energy" if sic in range(1300, 1400) else "Materials"
    if 2000 <= sic <= 2199:
        return "ConsumerStaples"
    if 2200 <= sic <= 2399 or 2500 <= sic <= 2599 or 3000 <= sic <= 3199 or 3630 <= sic <= 3659 or 3710 <= sic <= 3719 or 5200 <= sic <= 5999:
        return "ConsumerDiscretionary"
    if 2600 <= sic <= 2699 or 2800 <= sic <= 2829 or 2840 <= sic <= 2899 or 3200 <= sic <= 3499:
        return "Materials"
    if 2830 <= sic <= 2839 or 3840 <= sic <= 3851 or 8000 <= sic <= 8099:
        return "Healthcare"
    if 2900 <= sic <= 2999 or 4600 <= sic <= 4699:
        return "Energy"
    if 3500 <= sic <= 3569 or 3720 <= sic <= 3799 or 4000 <= sic <= 4599 or 4700 <= sic <= 4799:
        return "Industrials"
    if 3570 <= sic <= 3579 or 3660 <= sic <= 3699 or 7370 <= sic <= 7379:
        return "Technology"
    if 4800 <= sic <= 4899:
        return "CommunicationServices"
    if 4900 <= sic <= 4999:
        return "Utilities"
    if 6000 <= sic <= 6499 or 6700 <= sic <= 6799:
        return "Financials"
    if 6500 <= sic <= 6599 or sic == 6798:
        return "RealEstate"
    if 6798 == sic:
        return "RealEstate"
    return "Industrials"


def historical_peer_snapshot(
    snapshots: pd.DataFrame,
    decision_time,
    industry: str,
    maximum_age_days: int = 180,
) -> pd.DataFrame:
    dt = pd.Timestamp(decision_time)
    if dt.tzinfo is None:
        raise ValueError("Timezone-aware decision required")
    dt = dt.tz_convert("UTC")

    known = pd.to_datetime(snapshots["known_at"], utc=True)
    frame = snapshots.loc[known.le(dt)].copy()
    if frame.empty:
        return frame
    frame["_known_utc"] = known.loc[frame.index]
    frame = (
        frame.sort_values(["issuer_id", "period_end", "_known_utc", "accession_number"])
        .drop_duplicates(subset=["issuer_id"], keep="last")
        .drop(columns=["_known_utc"])
    )
    frame = frame.loc[frame["industry"].eq(industry)]
    age = (dt - pd.to_datetime(frame["period_end"], utc=True)).dt.days
    return frame.loc[age.between(0, maximum_age_days)].copy()


def robust_peer_zscore(values) -> pd.Series:
    s = pd.Series(values, dtype=float).replace([np.inf, -np.inf], np.nan).dropna()
    if len(s) < 10:
        return pd.Series(np.nan, index=s.index)
    lower = s.quantile(0.025)
    upper = s.quantile(0.975)
    clipped = s.clip(lower, upper)
    sigma = clipped.std(ddof=1)
    if not np.isfinite(sigma) or sigma <= 1e-12:
        return pd.Series(np.nan, index=s.index)
    return (clipped - clipped.mean()) / sigma


def working_capital_peer_scores(peers: pd.DataFrame) -> pd.DataFrame:
    df = peers.copy()
    df = df.replace([np.inf, -np.inf], np.nan).dropna(subset=["ar_excess", "inventory_excess"])
    if df["issuer_id"].nunique() < 10:
        return pd.DataFrame()
    if df["issuer_id"].duplicated().any():
        raise ValueError("Duplicate issuer")
    df["ar_z"] = robust_peer_zscore(df["ar_excess"])
    df["inventory_z"] = robust_peer_zscore(df["inventory_excess"])
    df["score"] = -0.5 * df["ar_z"] - 0.5 * df["inventory_z"]
    df["percentile"] = df["score"].rank(method="average", pct=True)
    df["selected"] = df["percentile"].ge(0.80)
    return df


def fetch_u3_peer_filings(
    cfg_v10: V10Config,
    out_dir: Path,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Fetch SEC companyfacts + submissions for the 106 CIK-mapped removed S&P 500 names."""
    sm = pd.read_parquet(cfg_v10.out_dir / "security_master.parquet")
    rem = sm.loc[sm["data_quality"].eq("REMOVED_MISSING_PRICE_AND_DELISTING") & sm["cik"].notna()].copy()
    rem = rem.drop_duplicates(subset=["cik"]).sort_values("ticker").reset_index(drop=True)

    sec_dir = out_dir / "sec_cache"
    cf_dir = sec_dir / "companyfacts"
    sub_dir = sec_dir / "submissions"
    cf_dir.mkdir(parents=True, exist_ok=True)
    sub_dir.mkdir(parents=True, exist_ok=True)

    ua = resolve_sec_user_agent()
    client = _RateLimitedSession(ua, cfg_v10.sec_min_interval_sec, cfg_v10.sec_max_retries)
    start_date = f"{cfg_v10.sec_start_year}-01-01"
    end_date = cfg_v10.eval_end

    # Optional read-only V5 submissions reuse
    v5_sub_dir = cfg_v10.root / "outputs" / "event_alpha_v5" / "sec_submissions"
    cf_ok = 0
    cf_fail = 0
    sub_ok = 0
    filing_rows = []
    sic_map: dict[str, str] = {}
    sm_rows = []

    for idx, row in enumerate(rem.itertuples(index=False), start=1):
        cik = int(row.cik)
        tk = str(row.ticker)
        if idx == 1 or idx % 25 == 0 or idx == len(rem):
            print(f"[V11 U3 SEC] {idx}/{len(rem)} {tk} (CIK{cik:010d})", flush=True)
        cf_dest = cf_dir / f"CIK{cik:010d}.json"
        cf_url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
        cf_data, _, _ = _load_or_fetch_json(client, cf_url, cf_dest)
        if cf_data is None:
            cf_fail += 1
            continue
        cf_ok += 1

        sub_dest = sub_dir / f"CIK{cik:010d}.json"
        sub_v5 = v5_sub_dir / f"CIK{cik:010d}.json"
        sub_url = f"https://data.sec.gov/submissions/CIK{cik:010d}.json"
        sub_data, sub_src, _ = _load_or_fetch_json(client, sub_url, sub_dest, read_only_fallback=sub_v5)
        if sub_data is None:
            continue
        sub_ok += 1
        sic = sub_data.get("sic", "")
        sec = sic_to_sector(sic)
        sic_map[tk] = sec
        sm_rows.append(
            {
                "security_id": str(row.security_id),
                "issuer_id": f"CIK{cik:010d}",
                "cik": cik,
                "ticker": tk,
                "sector": sec,
                "sic": str(sic),
                "data_quality": "U3_PEER_ONLY",
                "is_tradable": False,
            }
        )
        recent = sub_data.get("filings", {}).get("recent", sub_data if "form" in sub_data else {})
        filing_rows.extend(_extract_filings_from_record(recent, cik, tk, start_date, end_date, sub_src, "2026-12-23T00:00:00Z"))
        for extra in sub_data.get("filings", {}).get("files", []) if "filings" in sub_data else []:
            fname = str(extra.get("name", "")).strip()
            if not fname or str(extra.get("filingTo", "9999")) < start_date or str(extra.get("filingFrom", "0000")) > end_date:
                continue
            ex_data, ex_src, _ = _load_or_fetch_json(
                client,
                f"https://data.sec.gov/submissions/{fname}",
                sub_dir / fname,
                read_only_fallback=v5_sub_dir / fname,
            )
            if ex_data is not None:
                filing_rows.extend(_extract_filings_from_record(ex_data, cik, tk, start_date, end_date, ex_src, "2026-12-23T00:00:00Z"))

    filings_u3 = pd.DataFrame(filing_rows)
    if not filings_u3.empty:
        filings_u3 = filings_u3.drop_duplicates(subset=["accession_number"], keep="first").reset_index(drop=True)
    sm_u3 = pd.DataFrame(sm_rows)
    if not sm_u3.empty:
        # Adapt data_quality label temporarily for V10 extractor reuse
        sm_for_ext = sm_u3.copy()
        sm_for_ext["data_quality"] = "U0_PEER_EXTRACT"
        cal = build_xnys_calendar("2013-01-01", "2027-01-15")
        cfg_u3 = V10Config(sec_cache_dir=sec_dir)
        raw_u3, _ = extract_raw_xbrl_facts(filings_u3, sm_for_ext, cfg_u3, cal)
        snaps_u3, cov_u3, _ = build_pit_quarterly_snapshots(raw_u3, filings_u3, cal, cfg_u3)
        snaps_u3["is_tradable"] = False
        snaps_u3["universe_source"] = "U3_EXPOST_REMOVED_SP500"
    else:
        snaps_u3 = pd.DataFrame()
        cov_u3 = pd.DataFrame()

    # Save artifacts
    filings_u3.to_parquet(out_dir / "u3_removed_filings.parquet", index=False)
    snaps_u3.to_parquet(out_dir / "u3_removed_snapshots.parquet", index=False)
    sm_u3.to_parquet(out_dir / "u3_removed_meta.parquet", index=False)

    meta = {
        "removed_ciks_requested": int(len(rem)),
        "companyfacts_ok": cf_ok,
        "companyfacts_failed": cf_fail,
        "submissions_ok": sub_ok,
        "u3_unique_filings": int(len(filings_u3)),
        "u3_snapshots": int(len(snaps_u3)),
        "u3_issuers_with_inv_ar": int(snaps_u3.loc[snaps_u3["inv_q0"].notna() & snaps_u3["ar_q0"].notna(), "issuer_id"].nunique()) if not snaps_u3.empty else 0,
        "u3_tradable": False,
        "disclosure": "Ex-post selected peer sensitivity universe from Wikipedia removed S&P 500 CIKs; historical SEC SIC used for sector mapping.",
    }
    return snaps_u3, sm_u3, meta


def generate_s12_with_peer_universe(
    tradable_snapshots: pd.DataFrame,
    peer_snapshots: pd.DataFrame,
    eligible_mask: pd.DataFrame,
    cfg: V10Config,
    sleeve_name: str = "S12_working_capital",
) -> tuple[list[EventCandidate], pd.DataFrame, dict]:
    """Replicate EXACT frozen S12 rule while drawing industry peers from `peer_snapshots`.

    U3 peer-only issuers NEVER generate tradable events.
    """
    def _attach_wc(df: pd.DataFrame) -> pd.DataFrame:
        out = df.copy()
        out["industry"] = out["sector"]
        out["s12_elig_sec"] = ~out["sector"].isin(EXCLUDED_SECTORS_ACCRUAL_WC)
        ar_l, inv_l = [], []
        for r in out.itertuples(index=False):
            if not r.s12_elig_sec:
                ar_l.append(np.nan)
                inv_l.append(np.nan)
                continue
            wc = working_capital_features(r.ar_q0, r.ar_q4, r.inv_q0, r.inv_q4, r.rev_q0, r.rev_q4)
            if wc is None:
                ar_l.append(np.nan)
                inv_l.append(np.nan)
            else:
                ar_l.append(wc["ar_excess"])
                inv_l.append(wc["inventory_excess"])
        out["ar_excess"] = ar_l
        out["inventory_excess"] = inv_l
        return out

    trad_wc = _attach_wc(tradable_snapshots)
    peer_wc = _attach_wc(peer_snapshots)
    peer_wc = peer_wc.loc[peer_wc["s12_elig_sec"] & peer_wc["ar_excess"].notna() & peer_wc["inventory_excess"].notna()].copy()

    cal = pd.DatetimeIndex(eligible_mask.index).sort_values().unique()
    date_to_pos = {d: i for i, d in enumerate(cal)}
    eval_start = pd.Timestamp(cfg.eval_start)
    eval_end = pd.Timestamp(cfg.eval_end)

    filings_eval = trad_wc.loc[
        pd.to_datetime(trad_wc["decision_date"]).between(eval_start, eval_end)
        & trad_wc["s12_elig_sec"]
    ].sort_values(["decision_date", "known_at", "issuer_id", "accession_number"])

    study_rows = []
    events: list[EventCandidate] = []
    last_fired_pos: dict[str, int] = {}
    excl_peers = 0
    excl_missing = 0
    excl_elig = 0
    peer_counts = []
    cache: dict[tuple[pd.Timestamp, str], pd.DataFrame] = {}

    for row in filings_eval.itertuples(index=False):
        dec_ts = pd.Timestamp(row.decision_date).normalize()
        if dec_ts not in date_to_pos:
            continue
        tk = str(row.ticker)
        iid = str(row.issuer_id)
        if tk not in eligible_mask.columns or not bool(eligible_mask.at[dec_ts, tk]):
            excl_elig += 1
            continue
        if not (np.isfinite(row.ar_excess) and np.isfinite(row.inventory_excess)):
            excl_missing += 1
            continue
        ind = str(row.industry)
        dec_utc = pd.Timestamp(row.known_at)
        dec_utc = dec_utc.tz_localize("UTC") if dec_utc.tzinfo is None else dec_utc.tz_convert("UTC")
        key = (dec_ts, ind)
        if key not in cache:
            # All peers known by end of decision session (using exact decision_close_utc proxy via dec_ts + 23:59 UTC or known_at)
            dec_end_utc = pd.Timestamp(year=dec_ts.year, month=dec_ts.month, day=dec_ts.day, hour=23, minute=59, second=59, tz="UTC")
            p_raw = historical_peer_snapshot(peer_wc, dec_end_utc, ind, maximum_age_days=cfg.max_statement_age_days)
            cache[key] = working_capital_peer_scores(p_raw)
        scored_peers = cache[key]
        if scored_peers.empty or iid not in set(scored_peers["issuer_id"]):
            excl_peers += 1
            continue
        match = scored_peers.loc[scored_peers["issuer_id"] == iid].iloc[0]
        n_p = int(len(scored_peers))
        peer_counts.append(n_p)
        pct = float(match["percentile"])
        sc = float(match["score"])
        study_rows.append(
            {
                "sleeve": sleeve_name,
                "issuer_id": iid,
                "ticker": tk,
                "sector": ind,
                "signal_date": dec_ts,
                "execution_date": pd.Timestamp(row.execution_date),
                "period_end": pd.Timestamp(row.period_end),
                "statement_age_days": int(row.statement_age_days),
                "known_at": pd.Timestamp(row.known_at),
                "peer_count": n_p,
                "score": sc,
                "industry_pct": pct,
                "is_top20": bool(pct >= cfg.top_quantile),
            }
        )
        if pct >= cfg.top_quantile:
            pos = date_to_pos[dec_ts]
            if pos - last_fired_pos.get(tk, -10_000) < cfg.s12_hold:
                continue
            events.append(
                EventCandidate(
                    sleeve=sleeve_name,
                    ticker=tk,
                    sector=ind,
                    signal_date=dec_ts,
                    hold_bars=cfg.s12_hold,
                    score=pct,
                    reason=f"s12_u3_z={sc:.2f},pct={pct:.2f},peers={n_p}",
                )
            )
            last_fired_pos[tk] = pos

    study_df = pd.DataFrame(study_rows)
    events.sort(key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve))
    meta = {
        "sleeve": sleeve_name,
        "status": "AVAILABLE" if events else "INSUFFICIENT_COVERAGE",
        "n_events": len(events),
        "n_study_obs": len(study_df),
        "unique_issuers": int(study_df["ticker"].nunique()) if not study_df.empty else 0,
        "excluded_min_peers": excl_peers,
        "excluded_missing_raw": excl_missing,
        "excluded_liq_or_stale": excl_elig,
        "median_peer_count": float(np.median(peer_counts)) if peer_counts else 0.0,
    }
    return events, study_df, meta
