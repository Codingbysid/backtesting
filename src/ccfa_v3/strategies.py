"""Phase V3: 7 strategy sleeves, matched market/sector controls, and nested portfolio manager."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.ccfa_v2_1.challengers import CHALLENGER_SPECS, run_challenger
from src.ccfa_v3.engine import simulate_v3
from src.ccfa_v3.metrics import calc_sharpe
from src.ccfa_v3.panel_builder import ETFS
from src.ccfa_v3.v22_nested import cap_portfolio


def _spread(signal: pd.DataFrame, eligible: pd.DataFrame, threshold: float) -> pd.DataFrame:
    s = signal.where(eligible)
    good = (s.count(axis=1) >= 4) & (s.max(axis=1) > threshold) & (s.min(axis=1) < -threshold)
    long_pos = s.rank(axis=1, method="first", ascending=False).eq(1)
    short_pos = s.rank(axis=1, method="first", ascending=True).eq(1)
    return ((long_pos.astype(float) - short_pos.astype(float)) * 0.50).mul(good, axis=0)


def _centered(x: pd.DataFrame, mask: pd.DataFrame) -> pd.DataFrame:
    xm = x.where(mask)
    return xm.sub(xm.median(axis=1), axis=0)


def build_v3_sleeves(
    opens: pd.DataFrame,
    closes: pd.DataFrame,
    eligible: pd.DataFrame,
    kind: pd.DataFrame,
    scores: pd.DataFrame,
    rv_nested_weights: pd.DataFrame,
) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame], dict[str, pd.DataFrame]]:
    """
    Build all 7 V3 strategy sleeves, matched controls, and auxiliary CCFA books.
    All signals at decision date `t` depend strictly on prices/scores <= `t`.
    """
    elig = eligible.astype(bool) & closes.notna() & opens.notna()
    equity = elig & kind.eq("stock")
    etf = elig & kind.eq("etf")

    r = closes.pct_change(fill_method=None)
    vol = r.rolling(20, min_periods=15).std().shift(1).replace(0.0, np.nan)
    gap = opens / closes.shift(1) - 1.0

    # CCFA books
    w_prod, _ = run_challenger(scores, CHALLENGER_SPECS[0])
    w_mod, _ = run_challenger(scores, CHALLENGER_SPECS[3])
    base = w_prod.reindex(columns=closes.columns, fill_value=0.0).where(elig, 0.0)
    moderate = w_mod.reindex(columns=closes.columns, fill_value=0.0).where(elig, 0.0)

    basket = base.copy()
    fade_mask = base["USO"] < 0.0
    for t in ("FRO", "DHT", "TNK", "INSW"):
        if t in basket.columns:
            basket.loc[fade_mask, t] = 0.125
    basket = cap_portfolio(basket.where(elig, 0.0))

    s3_rev = _spread(-_centered(r, equity) / vol, equity, 1.25).where(elig, 0.0)
    s4_mom = _spread(_centered(closes.shift(5) / closes.shift(65) - 1.0, equity), equity, 0.06).where(elig, 0.0)
    s5_gap = _spread(-_centered(gap, equity) / vol, equity, 1.0).where(elig, 0.0)
    s6_sec = _spread(-_centered(closes / closes.shift(5) - 1.0, etf), etf, 0.02).where(elig, 0.0)

    if "SPY" in closes.columns:
        spyvol = r["SPY"].rolling(20, min_periods=15).std()
        high_vol = spyvol > spyvol.shift(1).rolling(126, min_periods=90).quantile(0.75)
        s7_vol = _spread(-_centered(r, etf) / vol, etf, 1.0).mul(high_vol.fillna(False), axis=0).where(elig, 0.0)
    else:
        s7_vol = base * 0.0

    sleeves = {
        "S1_ccfa_fade": base,
        "S2_dynamic_tanker_rv": rv_nested_weights.reindex(columns=closes.columns, fill_value=0.0).where(elig, 0.0),
        "S3_equity_reversal": s3_rev,
        "S4_equity_momentum": s4_mom,
        "S5_overnight_gap_delayed": s5_gap,
        "S6_sector_etf_rv": s6_sec,
        "S7_vol_regime_etf": s7_vol,
    }

    # Controls
    ctrl_spy = base * 0.0
    if "SPY" in closes.columns:
        ctrl_spy["SPY"] = np.where(elig["SPY"], 0.50, 0.0)

    sector_etfs = [t for t in ETFS if t not in ("USO", "SPY") and t in closes.columns]
    ctrl_sec = base * 0.0
    if sector_etfs:
        sec_elig = elig[sector_etfs]
        counts = sec_elig.sum(axis=1).replace(0, np.nan)
        for t in sector_etfs:
            ctrl_sec[t] = (1.0 / counts).where(sec_elig[t], 0.0).fillna(0.0)
        ctrl_sec = cap_portfolio(ctrl_sec)

    controls = {
        "Control_SPY_BH": ctrl_spy,
        "Control_EW_Sector_ETFs": ctrl_sec,
    }
    aux = {"base": base, "moderate": moderate, "basket": basket}
    return sleeves, controls, aux


def build_v3_portfolio_combinations(
    sleeves: dict[str, pd.DataFrame],
    opens: pd.DataFrame,
    cost_bps: pd.DataFrame,
    borrow_bps: pd.DataFrame,
    warmup_end: int = 252,
    block_len: int = 63,
    purge: int = 10,
) -> tuple[dict[str, pd.DataFrame], dict[str, dict[str, pd.Series]], pd.DataFrame]:
    """
    Build V3 portfolio manager allocations:
    - `V3_equal_budget_all7`: equal 1/7 weight across all 7 sleeves.
    - `V3_nested_admitted`: outer-block expanding nested inner-CV admission (at 1.5x stress).
    - `V3_invvol_admitted`: training-only inverse-volatility weighting across admitted sleeves.
    """
    sleeve_names = list(sleeves.keys())
    n = len(opens)

    w_eq7 = cap_portfolio(sum(sleeves.values()) / float(len(sleeve_names)))
    w_nested = next(iter(sleeves.values())) * 0.0
    w_invvol = w_nested.copy()

    # Track time-varying sleeve scales for accurate independent-opening attribution
    scales_eq7 = {s: pd.Series(1.0 / len(sleeve_names), index=opens.index) for s in sleeve_names}
    scales_nested = {s: pd.Series(0.0, index=opens.index) for s in sleeve_names}
    scales_invvol = {s: pd.Series(0.0, index=opens.index) for s in sleeve_names}

    admit_log: list[dict] = []

    for start in range(warmup_end, n - 2, block_len):
        train_end = start - purge
        stop = min(start + block_len, n)
        val_min = min(90, train_end // 2)
        val_blocks = np.array_split(np.arange(val_min, train_end), 2)

        admitted: list[str] = []
        tr_vols: dict[str, float] = {}
        inner_scores: dict[str, float] = {}

        for s_name in sleeve_names:
            sw = sleeves[s_name].iloc[:train_end]
            fold_srs: list[float] = []
            fold_means: list[float] = []
            for blk in val_blocks:
                vs = int(blk[0]) + purge
                ve = int(blk[-1]) + 1
                if ve - vs < 25:
                    continue
                if sw.iloc[vs:ve].abs().sum().sum() == 0:
                    continue
                p_val = simulate_v3(
                    sw.iloc[vs:ve],
                    opens.iloc[vs:ve],
                    cost_bps.iloc[vs:ve],
                    borrow_bps.iloc[vs:ve],
                    stress=1.5,
                )
                fold_srs.append(calc_sharpe(p_val["net"]))
                fold_means.append(float(p_val["net"].mean()))

            p_tr_1x = simulate_v3(
                sw, opens.iloc[:train_end], cost_bps.iloc[:train_end], borrow_bps.iloc[:train_end], stress=1.0
            )
            sd_tr = float(p_tr_1x["net"].std(ddof=1))
            if sd_tr > 1e-8:
                tr_vols[s_name] = sd_tr

            if fold_srs and float(np.mean(fold_srs)) > 0.0 and float(np.mean(fold_means)) > 0.0:
                admitted.append(s_name)
                inner_scores[s_name] = float(np.mean(fold_srs))

        if admitted:
            k_adm = len(admitted)
            blk_w_nest = sum(sleeves[s].iloc[start:stop] for s in admitted) / float(k_adm)
            w_nested.iloc[start:stop] = cap_portfolio(blk_w_nest)
            for s in admitted:
                scales_nested[s].iloc[start:stop] = 1.0 / float(k_adm)

            inv_vols = {s: 1.0 / tr_vols[s] for s in admitted if s in tr_vols}
            if inv_vols:
                tot_inv = sum(inv_vols.values())
                iv_weights = {s: v / tot_inv for s, v in inv_vols.items()}
            else:
                iv_weights = {s: 1.0 / float(k_adm) for s in admitted}

            blk_w_iv = sum(iv_weights[s] * sleeves[s].iloc[start:stop] for s in admitted)
            w_invvol.iloc[start:stop] = cap_portfolio(blk_w_iv)
            for s in admitted:
                scales_invvol[s].iloc[start:stop] = iv_weights[s]

        admit_log.append(
            {
                "train_through": str(opens.index[train_end - 1].date()),
                "decision_start": str(opens.index[start].date()),
                "decision_end": str(opens.index[stop - 1].date()),
                "admitted_sleeves": ",".join(admitted) if admitted else "cash",
                "n_admitted": int(len(admitted)),
                "inner_scores": str({k: round(v, 3) for k, v in inner_scores.items()}),
            }
        )

    portfolios = {
        "V3_equal_budget_all7": w_eq7,
        "V3_nested_admitted": w_nested,
        "V3_invvol_admitted": w_invvol,
    }
    scale_maps = {
        "V3_equal_budget_all7": scales_eq7,
        "V3_nested_admitted": scales_nested,
        "V3_invvol_admitted": scales_invvol,
    }
    return portfolios, scale_maps, pd.DataFrame(admit_log)


def sector_forecast(opens, closes, eligible, costs, borrow):
    """One-session cross-sectional sector forecast with a round-trip hurdle.

    Fit a pooled ridge model on the last 126 resolved sessions. At close t,
    labels through decision t-2 are known. No use of t+1 opens in selection.
    """
    cols = [t for t in ETFS if t not in ("USO", "SPY") and t in closes]
    out = closes * 0.0
    out.loc[:, :] = 0.0
    if len(cols) < 4:
        return out
    c, o = closes[cols], opens[cols]
    ok = eligible[cols].eq(1) & c.gt(0) & o.gt(0)
    features = []
    for horizon in (1, 5, 20):
        r = c.pct_change(horizon, fill_method=None).where(ok)
        features.append(r.rank(axis=1, pct=True).sub(r.rank(axis=1, pct=True).mean(axis=1), axis=0))
    x = np.stack(features, axis=2)
    forward = (o.shift(-2) / o.shift(-1) - 1).where(ok)
    y = forward.sub(forward.mean(axis=1), axis=0).to_numpy()
    for t in range(147, len(c)):
        train = slice(t - 127, t - 1)
        valid = np.isfinite(x[train]).all(axis=2) & np.isfinite(y[train])
        if (valid.sum(axis=1) >= 4).sum() < 100:
            continue
        a, b = x[train][valid], y[train][valid]
        beta = np.linalg.solve(a.T @ a + 10 * np.eye(3), a.T @ b)
        pred = pd.Series(x[t] @ beta, index=cols).dropna().sort_values()
        if len(pred) < 4:
            continue
        w = pd.Series(0., index=cols)
        w.loc[pred.index[:2]] = -.25
        w.loc[pred.index[-2:]] = .25
        # Full exit and entry plus a conservative three calendar days of borrow.
        fees = 2 * w.abs().dot(costs.loc[c.index[t], cols])
        carry = -w.clip(upper=0).dot(borrow.loc[c.index[t], cols]) * 3 / 365
        if pred.dot(w.loc[pred.index]) > 1.5 * (fees + carry) / 10000:
            out.loc[c.index[t], cols] = w
    return out
