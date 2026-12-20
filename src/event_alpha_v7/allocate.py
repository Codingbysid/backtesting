"""Predeclared allocation variants. No parameter search."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd

from src.event_alpha.signals import EventCandidate


def prioritize_s4(events: list[EventCandidate]) -> list[EventCandidate]:
    """Admission priority S4, then S1, then S2. Within-sleeve score order is preserved."""
    base = {"S4_mom_pullback_20d": 3000.0, "S1_form4_cluster_60d": 2000.0, "S2_earn_20d": 1000.0}
    return [replace(event, score=base.get(event.sleeve, 0.0) + float(event.score)) for event in events]


def _vol_scale(raw: pd.Series, target: float, lookback: int) -> pd.Series:
    forecast = raw.shift(1).rolling(lookback, min_periods=20).std() * np.sqrt(252.0)
    scale = (target / forecast).clip(upper=1.0)
    scale = scale.fillna(1.0)
    return raw * scale


def combine_equal_risk(left: pd.Series, right: pd.Series, target: float = 0.08, lookback: int = 63) -> pd.Series:
    """Equal ex-ante risk from prior observations, then an 8% vol target and no leverage above 1."""
    both = pd.concat([left.rename("l"), right.rename("r")], axis=1).fillna(0.0)
    vol_l = both["l"].shift(1).rolling(lookback, min_periods=20).std()
    vol_r = both["r"].shift(1).rolling(lookback, min_periods=20).std()
    inv_l = 1.0 / vol_l.replace(0.0, np.nan)
    inv_r = 1.0 / vol_r.replace(0.0, np.nan)
    w_l = (inv_l / (inv_l + inv_r)).fillna(0.5)
    raw = w_l * both["l"] + (1.0 - w_l) * both["r"]
    return _vol_scale(raw, target, lookback)


def sleeve_risk_budget_returns(sleeve_daily: dict[str, pd.Series], target: float = 0.08, lookback: int = 63) -> pd.Series:
    """Each sleeve may use at most one third of portfolio risk. Unused budget stays in cash."""
    frame = pd.DataFrame(sleeve_daily).fillna(0.0)
    vols = frame.shift(1).rolling(lookback, min_periods=20).std()
    weights = pd.DataFrame(0.0, index=frame.index, columns=frame.columns)
    n = len(frame.columns)
    for dt in frame.index:
        active = [c for c in frame.columns if np.isfinite(vols.at[dt, c]) and float(vols.at[dt, c]) > 0]
        if not active:
            continue
        inv = pd.Series({c: 1.0 / float(vols.at[dt, c]) for c in active})
        raw_w = inv / inv.sum()
        capped = raw_w.clip(upper=1.0 / n)
        for c, w in capped.items():
            weights.at[dt, c] = float(w)
    raw = (frame * weights).sum(axis=1)
    return _vol_scale(raw, target, lookback)
