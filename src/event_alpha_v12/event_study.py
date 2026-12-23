"""Gated event study reusing corrected V10.1 causal matched random controls."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from src.event_alpha_v101.controls import evaluate_selected_controls, prepare_control_draws


def run_v12_event_study(
    events: pd.DataFrame,
    eligible: pd.DataFrame,
    opens: pd.DataFrame,
    closes: pd.DataFrame,
    volumes: pd.DataFrame,
    sector_map: dict[str, str],
    issuer_map: dict[str, str] | None = None,
    horizons: tuple[int, ...] = (5, 10, 20, 40, 60),
    draws: int = 500,
    seed: int = 42,
    cost_rt: float = 0.003,
) -> dict[str, Any]:
    """Run causal matched-control event study (no future filtering, no self-matching)."""
    if events.empty:
        return {"status": "EMPTY_EVENTS", "rows": []}

    records, selections = prepare_control_draws(
        events, eligible, closes, volumes, sector_map,
        issuer_map=issuer_map, draws=draws, seed=seed,
    )
    rows = []
    for h in horizons:
        res = evaluate_selected_controls(
            records, selections, opens, horizon=h, cost_rt=cost_rt,
            block_len=min(20, max(5, h // 2)), seed=seed,
        )
        rows.append({"horizon": int(h), **res})
    return {"status": "COMPLETED", "rows": rows, "matched_records": int(len(records))}
