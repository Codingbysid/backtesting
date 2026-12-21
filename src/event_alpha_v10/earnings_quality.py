"""S10 — Earnings quality and accounting accruals (frozen specification)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.event_alpha.signals import EventCandidate
from src.event_alpha_v10.config import EXCLUDED_SECTORS_ACCRUAL_WC, V10Config
from src.event_alpha_v10.fundamental_features import industry_percentile, latest_cross_section_at


def earnings_quality(
    net_income_ttm,
    operating_cash_flow_ttm,
    assets_now,
    assets_four_quarters_ago,
):
    """Exact frozen Section 13 earnings quality formula: -(TTM_NI - TTM_CFO) / AVG_ASSETS."""
    inputs = [net_income_ttm, operating_cash_flow_ttm, assets_now, assets_four_quarters_ago]
    if not np.isfinite(inputs).all():
        return np.nan
    if assets_now <= 0 or assets_four_quarters_ago <= 0:
        return np.nan
    average_assets = (assets_now + assets_four_quarters_ago) / 2.0
    accruals = (net_income_ttm - operating_cash_flow_ttm) / average_assets
    return float(-accruals)


def compute_s10_scores_on_snapshots(snapshots: pd.DataFrame) -> pd.DataFrame:
    df = snapshots.copy()
    df["industry"] = df["sector"]
    df["s10_eligible_sector"] = ~df["sector"].isin(EXCLUDED_SECTORS_ACCRUAL_WC)
    df["s10_raw"] = [
        earnings_quality(r.ttm_ni, r.ttm_cfo, r.assets_q0, r.assets_q4) if r.s10_eligible_sector else np.nan
        for r in df.itertuples(index=False)
    ]
    return df


def generate_s10_events(
    snapshots: pd.DataFrame,
    eligible_mask: pd.DataFrame,
    cfg: V10Config,
    sleeve_name: str = "S10_earnings_quality",
) -> tuple[list[EventCandidate], pd.DataFrame, dict]:
    """Generate S10 events strictly at newly available disclosures using causal peer cross-sections."""
    scored = compute_s10_scores_on_snapshots(snapshots)
    cal = pd.DatetimeIndex(eligible_mask.index).sort_values().unique()
    eval_start = pd.Timestamp(cfg.eval_start)
    eval_end = pd.Timestamp(cfg.eval_end)
    date_to_pos = {d: i for i, d in enumerate(cal)}

    # Only newly filed disclosures inside eval calendar trigger evaluation
    filings_eval = scored.loc[
        pd.to_datetime(scored["decision_date"]).between(eval_start, eval_end)
        & scored["s10_eligible_sector"]
    ].sort_values(["decision_date", "known_at", "issuer_id", "accession_number"])

    study_rows: list[dict] = []
    events: list[EventCandidate] = []
    last_fired_pos: dict[str, int] = {}
    excluded_peer_count = 0
    excluded_missing_raw = 0
    excluded_stale_or_elig = 0

    for dec_dt, day_grp in filings_eval.groupby("decision_date"):
        dec_ts = pd.Timestamp(dec_dt).normalize()
        if dec_ts not in date_to_pos:
            continue
        pos = date_to_pos[dec_ts]
        cs = latest_cross_section_at(scored, dec_ts, max_statement_age_days=cfg.max_statement_age_days)
        cs = cs.loc[cs["s10_eligible_sector"]].copy()
        if cs.empty:
            continue
        # Filter cross-section to liquidity-eligible stocks on dec_ts
        cs["liq_ok"] = [
            bool(eligible_mask.at[dec_ts, tk]) if tk in eligible_mask.columns else False
            for tk in cs["ticker"]
        ]
        cs_elig = cs.loc[cs["liq_ok"]].copy()
        cs_elig["s10_pct"] = industry_percentile(cs_elig, "s10_raw", industry_column="industry", minimum_peers=cfg.min_peers)
        pct_map = dict(zip(cs_elig["issuer_id"], cs_elig["s10_pct"]))
        raw_map = dict(zip(cs_elig["issuer_id"], cs_elig["s10_raw"]))
        peer_cnt_map = cs_elig.groupby("industry")["s10_raw"].count().to_dict()
        peer_max_known = pd.to_datetime(cs_elig["known_at"], utc=True).max()

        for row in day_grp.itertuples(index=False):
            iid = str(row.issuer_id)
            tk = str(row.ticker)
            if tk not in eligible_mask.columns or not bool(eligible_mask.at[dec_ts, tk]):
                excluded_stale_or_elig += 1
                continue
            raw_val = raw_map.get(iid, np.nan)
            if not np.isfinite(raw_val):
                excluded_missing_raw += 1
                continue
            pct = pct_map.get(iid, np.nan)
            peers = int(peer_cnt_map.get(row.sector, 0))
            if not np.isfinite(pct):
                excluded_peer_count += 1
                continue
            feat_known = max(pd.Timestamp(row.known_at), peer_max_known) if pd.notna(peer_max_known) else pd.Timestamp(row.known_at)
            exec_ts = pd.Timestamp(row.execution_timestamp_utc)
            assert feat_known < exec_ts, f"S10 PIT breach: {tk} feat_known={feat_known} >= exec={exec_ts}"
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
                    "raw_score": float(raw_val),
                    "score": float(raw_val),
                    "industry_pct": float(pct),
                    "is_top20": bool(pct >= cfg.top_quantile),
                }
            )
            if pct >= cfg.top_quantile:
                if pos - last_fired_pos.get(tk, -10_000) < cfg.s10_hold:
                    continue
                events.append(
                    EventCandidate(
                        sleeve=sleeve_name,
                        ticker=tk,
                        sector=str(row.sector),
                        signal_date=dec_ts,
                        hold_bars=cfg.s10_hold,
                        score=float(pct),
                        reason=f"s10_q={raw_val:.4f},pct={pct:.2f},peers={peers}",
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
        "excluded_liq_or_stale": excluded_stale_or_elig,
        "unique_issuers": int(study_df["ticker"].nunique()) if not study_df.empty else 0,
    }
    return events, study_df, meta
