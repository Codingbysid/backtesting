"""S11 — Revenue and operating-margin acceleration (frozen specification)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha.signals import EventCandidate
from src.event_alpha_v10.config import V10Config
from src.event_alpha_v10.fundamental_features import (
    industry_percentile,
    industry_standardize,
    latest_cross_section_at,
)


def acceleration_features(
    revenue_t,
    revenue_t1,
    revenue_t4,
    revenue_t5,
    operating_income_t,
    operating_income_t4,
):
    """Exact frozen Section 14 acceleration and margin-change formula."""
    values = [revenue_t, revenue_t1, revenue_t4, revenue_t5, operating_income_t, operating_income_t4]
    if not np.isfinite(values).all():
        return None
    if min(revenue_t, revenue_t1, revenue_t4, revenue_t5) <= 0:
        return None
    growth_now = revenue_t / revenue_t4 - 1.0
    growth_prior = revenue_t1 / revenue_t5 - 1.0
    margin_now = operating_income_t / revenue_t
    margin_prior = operating_income_t4 / revenue_t4
    return {
        "acceleration": float(growth_now - growth_prior),
        "margin_change": float(margin_now - margin_prior),
    }


def compute_s11_raw_on_snapshots(snapshots: pd.DataFrame) -> pd.DataFrame:
    df = snapshots.copy()
    df["industry"] = df["sector"]
    acc_list = []
    mc_list = []
    for r in df.itertuples(index=False):
        res = acceleration_features(r.rev_q0, r.rev_q1, r.rev_q4, r.rev_q5, r.oi_q0, r.oi_q4)
        if res is None:
            acc_list.append(np.nan)
            mc_list.append(np.nan)
        else:
            acc_list.append(res["acceleration"])
            mc_list.append(res["margin_change"])
    df["s11_acceleration"] = acc_list
    df["s11_margin_change"] = mc_list
    return df


def generate_s11_events(
    snapshots: pd.DataFrame,
    eligible_mask: pd.DataFrame,
    cfg: V10Config,
    sleeve_name: str = "S11_fundamental_accel",
) -> tuple[list[EventCandidate], pd.DataFrame, dict]:
    """Generate S11 events strictly at newly available disclosures using causal peer z-scores."""
    scored = compute_s11_raw_on_snapshots(snapshots)
    cal = pd.DatetimeIndex(eligible_mask.index).sort_values().unique()
    eval_start = pd.Timestamp(cfg.eval_start)
    eval_end = pd.Timestamp(cfg.eval_end)
    date_to_pos = {d: i for i, d in enumerate(cal)}

    filings_eval = scored.loc[
        pd.to_datetime(scored["decision_date"]).between(eval_start, eval_end)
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
        if cs.empty:
            continue
        cs["liq_ok"] = [
            bool(eligible_mask.at[dec_ts, tk]) if tk in eligible_mask.columns else False
            for tk in cs["ticker"]
        ]
        cs_elig = cs.loc[cs["liq_ok"]].copy()
        z_acc = industry_standardize(cs_elig, "s11_acceleration", industry_column="industry", minimum_peers=cfg.min_peers)
        z_mc = industry_standardize(cs_elig, "s11_margin_change", industry_column="industry", minimum_peers=cfg.min_peers)
        cs_elig["s11_score"] = 0.5 * z_acc + 0.5 * z_mc
        cs_elig["s11_pct"] = industry_percentile(cs_elig, "s11_score", industry_column="industry", minimum_peers=cfg.min_peers)

        score_map = dict(zip(cs_elig["issuer_id"], cs_elig["s11_score"]))
        pct_map = dict(zip(cs_elig["issuer_id"], cs_elig["s11_pct"]))
        acc_map = dict(zip(cs_elig["issuer_id"], cs_elig["s11_acceleration"]))
        mc_map = dict(zip(cs_elig["issuer_id"], cs_elig["s11_margin_change"]))
        peer_cnt_map = cs_elig.groupby("industry")["s11_score"].count().to_dict()
        peer_max_known = pd.to_datetime(cs_elig["known_at"], utc=True).max()

        for row in day_grp.itertuples(index=False):
            iid = str(row.issuer_id)
            tk = str(row.ticker)
            if tk not in eligible_mask.columns or not bool(eligible_mask.at[dec_ts, tk]):
                excluded_liq_or_stale += 1
                continue
            acc_v = acc_map.get(iid, np.nan)
            mc_v = mc_map.get(iid, np.nan)
            if not (np.isfinite(acc_v) and np.isfinite(mc_v)):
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
            assert feat_known < exec_ts, f"S11 PIT breach: {tk} feat_known={feat_known} >= exec={exec_ts}"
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
                    "raw_accel": float(acc_v),
                    "raw_margin_chg": float(mc_v),
                    "score": float(sc),
                    "industry_pct": float(pct),
                    "is_top20": bool(pct >= cfg.top_quantile),
                }
            )
            if pct >= cfg.top_quantile:
                if pos - last_fired_pos.get(tk, -10_000) < cfg.s11_hold:
                    continue
                events.append(
                    EventCandidate(
                        sleeve=sleeve_name,
                        ticker=tk,
                        sector=str(row.sector),
                        signal_date=dec_ts,
                        hold_bars=cfg.s11_hold,
                        score=float(pct),
                        reason=f"s11_z={sc:.2f},pct={pct:.2f},peers={peers}",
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
