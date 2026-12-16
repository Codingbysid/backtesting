"""A future news print must not move today's weight."""

import numpy as np
import pandas as pd

from src.ccfa_v2.adaptive_gates import shadow_targets


def test_future_news_does_not_change_past_weights():
    idx = pd.bdate_range("2024-01-02", periods=160)
    rng = np.random.default_rng(7)
    base = pd.DataFrame(
        {
            "news_z": rng.normal(0, 1, len(idx)),
            "buoy_phys_z": rng.normal(0, 1, len(idx)),
            "buoy_staleness_days": 0,
            "news_ok": True,
        },
        index=idx,
    )
    shocked = base.copy()
    shocked.iloc[-5:, shocked.columns.get_loc("news_z")] += 10.0
    left = shadow_targets(base, q=0.65, hold=1)
    right = shadow_targets(shocked, q=0.65, hold=1)
    pd.testing.assert_frame_equal(left.iloc[:-5], right.iloc[:-5])
