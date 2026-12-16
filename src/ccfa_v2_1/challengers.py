"""Phase 2 predeclared strategy challengers with causal freshness, warmup, and friction priority."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

import numpy as np
import pandas as pd

from src.ccfa_v2.config import TICKERS

WARMUP_SESSIONS = 10
MAX_BUOY_STALENESS_DAYS = 3
FRICTION_NEWS_THRESH = 1.5
FRICTION_BUOY_THRESH = 1.5
FRICTION_HOLD = 5


@dataclass(frozen=True)
class FadeDecision:
    hold: int
    gross: float


def adaptive_fade(news_z: float) -> FadeDecision:
    """Adaptive fade rule (G/H) downstream of freshness, warmup, and friction priority."""
    if news_z is None or not isfinite(news_z):
        return FadeDecision(0, 0.0)
    if news_z >= 2.5:
        return FadeDecision(7, 1.00)
    if news_z >= 2.0:
        return FadeDecision(5, 0.75)
    if news_z >= 1.5:
        return FadeDecision(3, 0.50)
    return FadeDecision(0, 0.0)


@dataclass(frozen=True)
class ChallengerSpec:
    name: str
    label: str
    fade_news_min: float
    fade_hold: int
    adaptive_hold: bool = False
    adaptive_gross: bool = False


CHALLENGER_SPECS: tuple[ChallengerSpec, ...] = (
    ChallengerSpec("A_production", "A: Production (News >= 2.0, Hold = 5)", 2.0, 5),
    ChallengerSpec("B_moderate_h5", "B: Moderate headline (News >= 1.5, Hold = 5)", 1.5, 5),
    ChallengerSpec("C_intermediate_h5", "C: Intermediate headline (News >= 1.75, Hold = 5)", 1.75, 5),
    ChallengerSpec("D_moderate_h3", "D: Moderate headline (News >= 1.5, Hold = 3)", 1.5, 3),
    ChallengerSpec("E_strong_h7", "E: Strong headline (News >= 2.0, Hold = 7)", 2.0, 7),
    ChallengerSpec("F_extended_h10", "F: Extended headline (News >= 2.0, Hold = 10)", 2.0, 10),
    ChallengerSpec("G_adaptive_hold", "G: Adaptive holding period (3/5/7, gross 1.0)", 1.5, 5, adaptive_hold=True, adaptive_gross=False),
    ChallengerSpec("H_adaptive_conv", "H: Adaptive holding + conviction (3/5/7, gross 0.50/0.75/1.00)", 1.5, 5, adaptive_hold=True, adaptive_gross=True),
)


def run_challenger(
    scores: pd.DataFrame,
    spec: ChallengerSpec,
    warmup_sessions: int = WARMUP_SESSIONS,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Generate target weights and event-audit flags for a predeclared challenger.

    Preserves exact production warmup, buoy staleness <= 3, missing news rejection,
    and friction priority (buoy >= 1.5 & news >= 1.5 -> 5-session friction book).
    """
    if not scores.index.is_unique or not scores.index.is_monotonic_increasing:
        raise ValueError("Expected ordered unique trading sessions")

    news_ok = scores["news_ok"].eq(True).fillna(False) if "news_ok" in scores.columns else pd.Series(True, index=scores.index)
    news = pd.to_numeric(scores["news_z"], errors="coerce").replace([np.inf, -np.inf], np.nan).where(news_ok)
    buoy = pd.to_numeric(scores["buoy_phys_z"], errors="coerce").replace([np.inf, -np.inf], np.nan)
    stale = pd.to_numeric(scores["buoy_staleness_days"], errors="coerce")

    ready = (
        stale.between(0, MAX_BUOY_STALENESS_DAYS).fillna(False)
        & buoy.notna()
        & news.notna()
    )
    if warmup_sessions > 1:
        warm_mask = pd.Series(np.arange(len(scores)) >= (warmup_sessions - 1), index=scores.index)
        ready = ready & warm_mask

    friction_raw = ready & buoy.ge(FRICTION_BUOY_THRESH) & news.ge(FRICTION_NEWS_THRESH)
    fade_raw = ready & news.ge(spec.fade_news_min) & ~friction_raw
    trigger_raw = friction_raw | fade_raw

    left = 0
    book = (0.0, 0.0, 0.0)
    rows: list[tuple[float, float, float]] = []
    accepted = np.zeros(len(scores), dtype=bool)
    regimes: list[str] = []

    for i in range(len(scores)):
        if left > 0:
            left -= 1
            rows.append(book)
            regimes.append(regimes[-1])
            continue

        if bool(friction_raw.iloc[i]):
            book = (0.50, 0.50, 0.00)
            left = FRICTION_HOLD - 1
            accepted[i] = True
            regimes.append("FRICTION_SLEEVE")
        elif bool(fade_raw.iloc[i]):
            nz = float(news.iloc[i])
            if spec.adaptive_hold:
                dec = adaptive_fade(nz)
                hold = dec.hold
                gross = dec.gross if spec.adaptive_gross else 1.0
            else:
                hold = spec.fade_hold
                gross = 1.0
            if hold > 0 and gross > 0.0:
                leg = gross / 2.0
                book = (leg, 0.0, -leg)
                left = hold - 1
                accepted[i] = True
                regimes.append("HEADLINE_FADE")
            else:
                book = (0.0, 0.0, 0.0)
                left = 0
                regimes.append("FLAT")
        else:
            book = (0.0, 0.0, 0.0)
            left = 0
            regimes.append("FLAT")
        rows.append(book)

    weights = pd.DataFrame(rows, index=scores.index, columns=list(TICKERS))
    meta = pd.DataFrame(
        {
            "ready": ready.to_numpy(dtype=bool),
            "signal_trigger": trigger_raw.to_numpy(dtype=bool),
            "accepted_signal": accepted,
            "friction_trigger": friction_raw.to_numpy(dtype=bool),
            "fade_trigger": fade_raw.to_numpy(dtype=bool),
            "regime": regimes,
        },
        index=scores.index,
    )
    return weights, meta


def build_all_challengers(scores: pd.DataFrame) -> dict[str, tuple[pd.DataFrame, pd.DataFrame]]:
    return {spec.name: run_challenger(scores, spec) for spec in CHALLENGER_SPECS}
