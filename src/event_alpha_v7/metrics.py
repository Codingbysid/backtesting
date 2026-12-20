"""Shared V7 metrics. Sharpe uses the V5 daily convention."""

from __future__ import annotations

import numpy as np
import pandas as pd

from event_v6.run import drawdown, gates
from scripts.event_alpha.run_v5_alpha import _cagr, _sharpe


def summarize(net: pd.Series, entries: int, weeks: int, expectancy: float, stress_sr: float) -> dict:
    sr = _sharpe(net)
    cagr = _cagr(net)
    dd = float(drawdown(net))
    out = {
        "lots": int(entries),
        "weeks": int(weeks),
        "rate": float(entries / weeks) if weeks else 0.0,
        "net_sr": sr,
        "cagr": cagr,
        "max_dd": dd,
        "vol": float(net.std(ddof=1) * np.sqrt(252.0)) if len(net) > 1 else 0.0,
        "expectancy": float(expectancy),
        "stress_sr": float(stress_sr),
        "recent_sr": _sharpe(net.loc["2025-01-01":]),
    }
    out.update(gates(entries, weeks, sr, cagr, dd, expectancy, stress_sr))
    return out


def spy_drawdown_mask(spy_close: pd.Series, threshold: float = -0.10) -> pd.Series:
    nav = spy_close / spy_close.iloc[0]
    dd = nav / nav.cummax() - 1.0
    return dd <= threshold
