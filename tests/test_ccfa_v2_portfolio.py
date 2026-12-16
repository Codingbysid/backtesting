"""Overlapping sleeves are netted before the gross cap, so costs see one book."""

import pandas as pd

from src.ccfa_v2.portfolio import combine_sleeves


def test_offsetting_sleeves_net_before_the_cap():
    idx = pd.bdate_range("2024-01-02", periods=3)
    fade = pd.DataFrame([[0.5, 0.0, -0.5]] * 3, index=idx, columns=["FRO", "STNG", "USO"])
    opposite = pd.DataFrame([[-0.5, 0.0, 0.5]] * 3, index=idx, columns=["FRO", "STNG", "USO"])
    net = combine_sleeves([fade, opposite])
    assert net.abs().sum().sum() == 0.0


def test_stacked_longs_scale_back_to_gross_one():
    idx = pd.bdate_range("2024-01-02", periods=2)
    a = pd.DataFrame([[0.5, 0.0, -0.5]] * 2, index=idx, columns=["FRO", "STNG", "USO"])
    b = pd.DataFrame([[0.5, 0.5, 0.0]] * 2, index=idx, columns=["FRO", "STNG", "USO"])
    net = combine_sleeves([a, b])
    assert net.abs().sum(axis=1).max() <= 1.0 + 1e-9
    assert net.abs().max().max() <= 0.5 + 1e-9
