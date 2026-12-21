"""S12 — Working-capital efficiency (frozen specification; never fills missing inventory with 0)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha.signals import EventCandidate
from src.event_alpha_v10.config import EXCLUDED_SECTORS_ACCRUAL_WC, V10Config
from src.event_alpha_v10.fundamental_features import (
    industry_percentile,
    industry_standardize,
    latest_cross_section_at,
)


def working_capital_features(
    receivables_now,
    receivables_prior,
    inventory_now,
    inventory_prior,
    revenue_now,
    revenue_prior,
):
    """Exact frozen Section 15 working-capital excess growth formula."""
    values = [receivables_now, receivables_prior, inventory_now, inventory_prior, revenue_now, revenue_prior]
    if not np.isfinite(values).all():
        return None
    if min(receivables_prior, inventory_prior, revenue_prior, revenue_now) <= 0:
        return None
    if min(receivables_now, inventory_now) < 0:
        return None
    revenue_growth = revenue_now / revenue_prior - 1.0
    receivable_growth = receivables_now / receivables_prior - 1.0
    inventory_growth = inventory_now / inventory_prior - 1.0
    return {
        "ar_excess": float(receivable_growth - revenue_growth),
        "inventory_excess": float(inventory_growth - revenue_growth),
    }


def compute_s12_raw_on_snapshots(snapshots: pd.DataFrame) -> pd.DataFrame:
    df = snapshots.copy()
    df["industry"] = df["sector"]
    df["s12_eligible_sector"] = ~df["sector"].isin(EXCLUDED_SECTORS_ACCRUAL_WC)
    ar_list = []
    inv_list = []
    for r in df.itertuples(index=False):
        if not r.s12_eligible_sector:
            ar_list.append(np.nan)
            inv_list.append(np.nan)
            continue
        res = working_capital_features(r.ar_q0, r.ar_q4, r.inv_q0, r.inv_q4, r.rev_q0, r.rev_q4)
        if res is None:
            ar_list.append(np.nan)
            inv_list.append(np.nan)
        else:
            ar_list.append(res["ar_excess"])
            inv_list.append(res["inventory_excess"])
    df["s12_ar_excess"] = ar_list
    df["s12_inv_excess"] = inv_list
    return df


def generate_s12_events(
    snapshots: pd.DataFrame,
    eligible_mask: pd.DataFrame,
    cfg: V10Config,
    sleeve_name: str = "S12_working_capital",
) -> tuple[list[EventCandidate], pd.DataFrame, dict]:
    """Generate S12 events strictly at newly available disclosures using causal peer z-scores."""
    scored = compute_s12_raw_on_snapshots(snapshots)
    cal = pd.DatetimeIndex(eligible_mask.index).sort_values().unique()
    eval_start = pd.Timestamp(cfg.eval_start)
    eval_end = pd.Timestamp(cfg.eval_end)
    date_to_pos = {d: i for i, d in enumerate(cal)}

    filings_eval = scored.loc[
        pd.to_datetime(scored["decision_date"]).between(eval_start, eval_end)
        & scored["s12_eligible_sector"]
    ].sort_values(["decision_date", "known_at", "issuer_id", "accession_number"])

    study_rows: list[dict] = []
    events: list[EventCandidate] = []
    last_fired_pos: dict[str, int] = {}
    excluded_peer_count = 0
    excluded_missing_raw = 0
    excluded_liq_or_stale = 0

    for dec_dt, day_grp in filings_eval.groupby("decision_date"):
        dec_ts = pd.Timestamp(dec_dt).normalize()
        if dec_ts not in date_to_pos:
            continue
        pos = date_to_pos[dec_ts]
        cs = latest_cross_section_at(scored, dec_ts, max_statement_age_days=cfg.max_statement_age_days)
        cs = cs.loc[cs["s12_eligible_sector"]].copy()
        if cs.empty:
            continue
        cs["liq_ok"] = [
            bool(eligible_mask.at[dec_ts, tk]) if tk in eligible_mask.columns else False
            for tk in cs["ticker"]
        ]
        cs_elig = cs.loc[cs["liq_ok"]].copy()
        z_ar = industry_standardize(cs_elig, "s12_ar_excess", industry_column="industry", minimum_peers=cfg.min_peers)
        z_inv = industry_standardize(cs_elig, "s12_inv_excess", industry_column="industry", minimum_peers=cfg.min_peers)
        cs_elig["s12_score"] = -0.5 * z_ar - 0.5 * z_inv
        cs_elig["s12_pct"] = industry_percentile(cs_elig, "s12_score", industry_column="industry", minimum_peers=cfg.min_peers)

        score_map = dict(zip(cs_elig["issuer_id"], cs_elig["s12_score"]))
        pct_map = dict(zip(cs_elig["issuer_id"], cs_elig["s12_pct"]))
        ar_map = dict(zip(cs_elig["issuer_id"], cs_elig["s12_ar_excess"]))
        inv_map = dict(zip(cs_elig["issuer_id"], cs_elig["s12_inv_excess"]))
        peer_cnt_map = cs_elig.groupby("industry")["s12_score"].count().to_dict()
        peer_max_known = pd.to_datetime(cs_elig["known_at"], utc=True).max()

        for row in day_grp.itertuples(index=False):
            iid = str(row.issuer_id)
            tk = str(row.ticker)
            if tk not in eligible_mask.columns or not bool(eligible_mask.at[dec_ts, tk]):
                excluded_liq_or_stale += 1
                continue
            ar_v = ar_map.get(iid, np.nan)
            inv_v = inv_map.get(iid, np.nan)
            if not (np.isfinite(ar_v) and np.isfinite(inv_v)):
                excluded_missing_raw += 1
                continue
            sc = score_map.get(iid, np.nan)
            pct = pct_map.get(iid, np.nan)
            peers = int(peer_cnt_map.get(row.sector, 0))
            if not (np.isfinite(sc) and np.isfinite(pct)):
                excluded_peer_count += 1
                continue
            feat_known = max(pd.Timestamp(row.known_at), peer_max_known) if pd.notna(peer_max_known) else pd.Timestamp(row.known_at)
            exec_ts = pd.Timestamp(row.execution_timestamp_utc)
            assert feat_known < exec_ts, f"S12 PIT breach: {tk} feat_known={feat_known} >= exec={exec_ts}"
            study_rows.append(
                {
                    "sleeve": sleeve_name,
                    "issuer_id": iid,
                    "ticker": tk,
                    "sector": str(row.sector),
                    "signal_date": dec_ts,
                    "execution_date": pd.Timestamp(row.execution_date),
                    "period_end": pd.Timestamp(row.period_end),
                    "statement_age_days": int(row.statement_age_days),
                    "known_at": pd.Timestamp(row.known_at),
                    "feature_known_at": feat_known,
                    "peer_count": peers,
                    "raw_ar_excess": float(ar_v),
                    "raw_inv_excess": float(inv_v),
                    "score": float(sc),
                    "industry_pct": float(pct),
                    "is_top20": bool(pct >= cfg.top_quantile),
                }
            )
            if pct >= cfg.top_quantile:
                if pos - last_fired_pos.get(tk, -10_000) < cfg.s12_hold:
                    continue
                events.append(
                    EventCandidate(
                        sleeve=sleeve_name,
                        ticker=tk,
                        sector=str(row.sector),
                        signal_date=dec_ts,
                        hold_bars=cfg.s12_hold,
                        score=float(pct),
                        reason=f"s12_z={sc:.2f},pct={pct:.2f},peers={peers}",
                    )
                )
                last_fired_pos[tk] = pos

    study_df = pd.DataFrame(study_rows)
    events.sort(key=lambda e: (e.signal_date, -e.score, e.ticker, e.sleeve))
    meta = {
        "sleeve": sleeve_name,
        "status": "AVAILABLE" if len(events) > 0 else "INSUFFICIENT_COVERAGE",
        "n_events": len(events),
        "n_study_obs": len(study_df),
        "excluded_min_peers": excluded_peer_count,
        "excluded_missing_raw": excluded_missing_raw,
        "excluded_liq_or_stale": excluded_liq_or_stale,
        "unique_issuers": int(study_df["ticker"].nunique()) if not study_df.empty else 0,
    }
    return events, study_df, meta
