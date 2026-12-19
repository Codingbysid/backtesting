"""Event Alpha V4: orthogonal event families, causal features, and purged OOS ranking."""

from src.event_alpha_v4.ranking_v4 import build_oos_ranked_events
from src.event_alpha_v4.signals_v4 import (
    FEATURE_COLUMNS,
    extract_causal_event_features,
    generate_s1_insider_60d,
    generate_s2_pead_gap_events,
    generate_s2_sector_20d,
    generate_s4_mom_pullback_events,
)

__all__ = [
    "FEATURE_COLUMNS",
    "build_oos_ranked_events",
    "extract_causal_event_features",
    "generate_s1_insider_60d",
    "generate_s2_pead_gap_events",
    "generate_s2_sector_20d",
    "generate_s4_mom_pullback_events",
]
