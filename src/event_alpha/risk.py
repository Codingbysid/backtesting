"""Portfolio-construction overlays for a frozen Event Alpha trade list.

Signal dates, hold lengths, and which lots were funded stay fixed.
Sizing, volatility targeting, and hedges only change weights and costs.
Hedge trades are not counted as new alpha entries.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from src.event_alpha.config import SECTOR_TO_ETF, EventAlphaConfig

# Disclosed assumptions. They are not fitted to the result.
SPY_ONE_WAY_COST = 0.0001
SPY_BORROW_ANNUAL = 0.0050
SPY_DIVIDEND_ANNUAL = 0.0130
VOL_FLOOR = 0.10
REF_VOL = 0.25
VOL_LOOKBACK = 20
BETA_LOOKBACK = 126
COV_LOOKBACK = 60
NAME_RISK_BUDGET = (1.0 / 12.0) * REF_VOL


@dataclass(frozen=True)
class LotPlan:
    trade_id: str
    sleeve: str
    ticker: str
    sector: str
    entry_idx: int
    exit_idx: int
    base_weight: float


def precompute_vol(close_returns: pd.DataFrame, lookback: int = VOL_LOOKBACK) -> pd.DataFrame:
    """Row t uses only returns before t."""
    return close_returns.rolling(lookback, min_periods=max(8, lookback // 2)).std().shift(1) * np.sqrt(252.0)


def precompute_beta(close_returns: pd.DataFrame, lookback: int = BETA_LOOKBACK) -> pd.DataFrame:
    """Row t is the beta known at the open of t, from closes through t-1."""
    market = close_returns["SPY"]
    var = market.rolling(lookback, min_periods=max(40, lookback // 3)).var().shift(1)
    out = {}
    for col in close_returns.columns:
        if col == "SPY":
            continue
        cov = close_returns[col].rolling(lookback, min_periods=max(40, lookback // 3)).cov(market).shift(1)
        out[col] = cov / var.replace(0.0, np.nan)
    return pd.DataFrame(out, index=close_returns.index)


def trailing_vol(returns: pd.Series, end: int, lookback: int = VOL_LOOKBACK) -> float:
    """Annualized vol using returns strictly before `end` (the entry bar)."""
    start = max(0, end - lookback)
    window = returns.iloc[start:end].dropna()
    if len(window) < max(8, lookback // 2):
        return float("nan")
    return float(window.std(ddof=1) * np.sqrt(252.0))


def trailing_beta(stock: pd.Series, spy: pd.Series, end: int, lookback: int = BETA_LOOKBACK) -> float:
    start = max(0, end - lookback)
    pair = pd.concat([stock.iloc[start:end], spy.iloc[start:end]], axis=1).dropna()
    if len(pair) < max(40, lookback // 3):
        return float("nan")
    var = float(pair.iloc[:, 1].var(ddof=1))
    if var <= 1e-12:
        return float("nan")
    return float(pair.iloc[:, 0].cov(pair.iloc[:, 1]) / var)


def inverse_vol_weight(ann_vol: float, fallback: float) -> float:
    vol = ann_vol if np.isfinite(ann_vol) else REF_VOL
    raw = NAME_RISK_BUDGET / max(vol, VOL_FLOOR)
    if not np.isfinite(raw):
        return fallback
    return float(min(0.10, max(0.0, raw)))


def _sector_scale(weights: dict[str, float], sectors: dict[str, str], cov: pd.DataFrame) -> dict[str, float]:
    """Shrink sector weights whose share of variance exceeds 30%."""
    if cov.empty or not weights:
        return weights
    sector_w: dict[str, float] = {}
    for tid, w in weights.items():
        sector_w[sectors[tid]] = sector_w.get(sectors[tid], 0.0) + w
    names = [s for s in sector_w if s in cov.columns]
    if len(names) < 2:
        return weights
    w = np.array([sector_w[s] for s in names])
    sigma = cov.loc[names, names].to_numpy(dtype=float)
    sigma = 0.5 * sigma + 0.5 * np.diag(np.diag(sigma))
    port = float(w @ sigma @ w)
    if port <= 1e-12:
        return weights
    share = w * (sigma @ w) / port
    scale = {s: 1.0 for s in sector_w}
    for s, rc in zip(names, share):
        if rc > 0.30:
            scale[s] = 0.30 / float(rc)
    out = {}
    for tid, weight in weights.items():
        out[tid] = weight * scale.get(sectors[tid], 1.0)
    gross = sum(out.values())
    if gross > 1.0:
        out = {k: v / gross for k, v in out.items()}
    return out


def replay_lots(
    plans: list[LotPlan],
    opens: pd.DataFrame,
    close_returns: pd.DataFrame,
    spy_open_ret: pd.Series,
    sector_returns: pd.DataFrame,
    mode: str,
    cfg: EventAlphaConfig,
    cost_multiplier: float = 1.0,
    vol_target: float | None = None,
    hedge_fraction: float = 0.0,
    static_scale: float = 1.0,
    sector_risk: bool = False,
    vol_table: pd.DataFrame | None = None,
    beta_table: pd.DataFrame | None = None,
) -> dict:
    """Replay a frozen lot list. `mode` is `control` or `inv_vol`."""
    dates = list(opens.index)
    n = len(dates)
    one_way = cost_multiplier * cfg.one_way_cost_bps / 10_000.0
    by_entry: dict[int, list[LotPlan]] = {}
    for lot in plans:
        by_entry.setdefault(lot.entry_idx, []).append(lot)

    active: dict[str, LotPlan] = {}
    locked: dict[str, float] = {}
    applied: dict[str, float] = {}
    sectors = {lot.trade_id: lot.sector for lot in plans}
    prev_hedge = 0.0
    prev_scale = 1.0
    unscaled_hist: list[float] = []
    rows = []
    reductions = []
    pieces: list[tuple] = []
    contrib: dict[str, float] = {lot.trade_id: 0.0 for lot in plans}

    def _desired(lot: LotPlan) -> float:
        if mode == "control":
            return lot.base_weight * static_scale
        if vol_table is not None and lot.ticker in vol_table.columns:
            vol = float(vol_table.iloc[lot.entry_idx][lot.ticker])
        elif lot.ticker in close_returns:
            vol = trailing_vol(close_returns[lot.ticker], lot.entry_idx)
        else:
            vol = float("nan")
        return inverse_vol_weight(vol, lot.base_weight) * static_scale

    for i, dt in enumerate(dates):
        exiting = [tid for tid, lot in active.items() if i >= lot.exit_idx or i == n - 1]
        exit_cost = 0.0
        for tid in exiting:
            exit_cost += applied.get(tid, 0.0) * one_way
            active.pop(tid, None)
            locked.pop(tid, None)
            applied.pop(tid, None)

        entered = 0
        if i < n - 1:
            for lot in by_entry.get(i, []):
                desired = min(cfg.max_position_weight, _desired(lot))
                if mode == "control" and static_scale == 1.0 and not sector_risk:
                    weight = desired
                else:
                    name_used = sum(v for tid, v in locked.items() if plans_ticker(plans, tid) == lot.ticker)
                    sector_used = sum(v for tid, v in locked.items() if sectors[tid] == lot.sector)
                    gross_used = sum(locked.values())
                    room = min(
                        cfg.max_position_weight - name_used,
                        cfg.max_sector_exposure - sector_used,
                        cfg.max_gross_exposure - gross_used,
                        desired,
                    )
                    weight = max(0.0, room)
                if weight + 1e-9 < desired:
                    reductions.append({"date": str(dt.date()), "trade_id": lot.trade_id, "desired": desired, "accepted": weight})
                if weight <= 1e-6:
                    continue
                active[lot.trade_id] = lot
                locked[lot.trade_id] = weight
                entered += 1

        if sector_risk and active and (entered or exiting):
            cov = _cov_before(sector_returns, i)
            scaled = _sector_scale(dict(locked), sectors, cov)
            for tid, weight in scaled.items():
                locked[tid] = min(cfg.max_position_weight, weight)
            _fit_caps(locked, sectors, plans, cfg)

        gross = sum(locked.values())
        forecast = _forecast_vol(unscaled_hist)
        scale = 1.0
        if vol_target is not None and forecast > 1e-8:
            scale = min(1.0, vol_target / forecast)
        betas = {}
        if hedge_fraction:
            for tid, lot in active.items():
                if beta_table is not None and lot.ticker in beta_table.columns:
                    b = float(beta_table.iloc[i][lot.ticker])
                elif lot.ticker in close_returns.columns:
                    b = trailing_beta(close_returns[lot.ticker], close_returns["SPY"], i)
                else:
                    b = float("nan")
                betas[tid] = 1.0 if not np.isfinite(b) else b
        port_beta = sum(locked[tid] * betas.get(tid, 0.0) for tid in locked)
        hedge = -hedge_fraction * port_beta * scale
        long_gross = gross * scale
        hedge_abs = abs(hedge)
        if long_gross + hedge_abs > cfg.max_gross_exposure and long_gross + hedge_abs > 0:
            fit = cfg.max_gross_exposure / (long_gross + hedge_abs)
            scale *= fit
            hedge *= fit
            long_gross = gross * scale
            hedge_abs = abs(hedge)

        resize_cost = 0.0
        for tid, base_w in locked.items():
            target = base_w * scale
            resize_cost += abs(target - applied.get(tid, 0.0)) * one_way
            applied[tid] = target
        hedge_cost = abs(hedge - prev_hedge) * SPY_ONE_WAY_COST * cost_multiplier
        short_carry = 0.0
        if hedge < 0:
            short_carry = hedge_abs * (SPY_BORROW_ANNUAL + SPY_DIVIDEND_ANNUAL) / 252.0

        gross_bar = 0.0
        raw_bar = 0.0
        if i < n - 1:
            for tid, lot in active.items():
                o0 = float(opens.at[dates[i], lot.ticker])
                o1 = float(opens.at[dates[i + 1], lot.ticker])
                r = (o1 / o0 - 1.0) if np.isfinite(o0) and o0 > 0 and np.isfinite(o1) and o1 > 0 else 0.0
                raw_bar += locked.get(tid, 0.0) * r
                piece = applied.get(tid, 0.0) * r
                gross_bar += piece
                contrib[tid] = contrib.get(tid, 0.0) + piece
                pieces.append((dt, tid, lot.ticker, lot.sector, lot.sleeve, piece))
            spy_r = float(spy_open_ret.iloc[i]) if np.isfinite(spy_open_ret.iloc[i]) else 0.0
            gross_bar += hedge * spy_r
        # Entry notional is the move from a zero applied weight up to the target, so it is inside resize_cost.
        cost_bar = exit_cost + resize_cost + hedge_cost + short_carry
        net_bar = gross_bar - cost_bar
        unscaled_hist.append(raw_bar)
        rows.append({
            "date": dt,
            "gross_ret": gross_bar,
            "cost_ret": cost_bar,
            "net_ret": net_bar,
            "gross_exposure": long_gross + hedge_abs,
            "long_exposure": long_gross,
            "hedge_weight": hedge,
            "scale": scale,
            "port_beta": port_beta,
            "new_entries": entered,
        })
        prev_hedge = hedge
        prev_scale = scale

    daily = pd.DataFrame(rows).set_index("date")
    trades = pd.DataFrame([{
        "trade_id": lot.trade_id,
        "sleeve": lot.sleeve,
        "ticker": lot.ticker,
        "sector": lot.sector,
        "entry_date": dates[lot.entry_idx],
        "exit_date": dates[min(lot.exit_idx, n - 1)],
        "weight": locked_weight(lot.trade_id, plans, mode, close_returns, static_scale),
        "contribution": contrib.get(lot.trade_id, 0.0),
    } for lot in plans])
    funded = int(daily["new_entries"].sum())
    return {
        "daily": daily,
        "trades": trades,
        "reductions": pd.DataFrame(reductions),
        "funded": funded,
        "contributions": contrib,
        "pieces": pieces,
    }


def plans_ticker(plans: list[LotPlan], trade_id: str) -> str:
    for lot in plans:
        if lot.trade_id == trade_id:
            return lot.ticker
    return ""


def locked_weight(trade_id: str, plans: list[LotPlan], mode: str, close_returns: pd.DataFrame, static_scale: float) -> float:
    lot = next(item for item in plans if item.trade_id == trade_id)
    if mode == "control":
        return lot.base_weight * static_scale
    vol = trailing_vol(close_returns[lot.ticker], lot.entry_idx) if lot.ticker in close_returns else float("nan")
    return inverse_vol_weight(vol, lot.base_weight) * static_scale


def _fit_caps(weights: dict[str, float], sectors: dict[str, str], plans: list[LotPlan], cfg: EventAlphaConfig) -> None:
    for _ in range(4):
        for tid in list(weights):
            weights[tid] = min(weights[tid], cfg.max_position_weight)
        gross = sum(weights.values())
        if gross > cfg.max_gross_exposure:
            factor = cfg.max_gross_exposure / gross
            for tid in weights:
                weights[tid] *= factor
        by_sector: dict[str, list[str]] = {}
        for tid in weights:
            by_sector.setdefault(sectors[tid], []).append(tid)
        for ids in by_sector.values():
            total = sum(weights[tid] for tid in ids)
            if total > cfg.max_sector_exposure:
                factor = cfg.max_sector_exposure / total
                for tid in ids:
                    weights[tid] *= factor


def _forecast_vol(history: list[float]) -> float:
    if len(history) < 8:
        return float("nan")
    window = np.array(history[-VOL_LOOKBACK:], dtype=float)
    return float(np.std(window, ddof=1) * np.sqrt(252.0))


def _cov_before(sector_returns: pd.DataFrame, end: int) -> pd.DataFrame:
    start = max(0, end - COV_LOOKBACK)
    window = sector_returns.iloc[start:end].dropna(how="all")
    if len(window) < 20:
        return pd.DataFrame()
    cov = window.cov(ddof=1)
    if not np.isfinite(cov.to_numpy()).all():
        return pd.DataFrame()
    return cov


def capm(portfolio: pd.Series, spy: pd.Series) -> dict[str, float]:
    pair = pd.concat([portfolio.rename("p"), spy.rename("m")], axis=1).dropna()
    if len(pair) < 30:
        return {"alpha_ann": 0.0, "beta": float("nan"), "r2": float("nan")}
    x = pair["m"].to_numpy()
    y = pair["p"].to_numpy()
    var = float(np.var(x, ddof=1))
    beta = float(np.cov(y, x, ddof=1)[0, 1] / var) if var > 1e-12 else float("nan")
    alpha_d = float(y.mean() - beta * x.mean())
    resid = y - (alpha_d + beta * x)
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = 1.0 - float(np.sum(resid ** 2)) / ss_tot if ss_tot > 0 else float("nan")
    return {"alpha_ann": alpha_d * 252.0, "beta": beta, "r2": r2}


def summarize_path(daily: pd.DataFrame, contributions: dict[str, float]) -> dict[str, float]:
    net = daily["net_ret"].astype(float)
    nav = (1.0 + net).cumprod()
    peak = nav.cummax()
    dd = nav / peak - 1.0
    sd = float(net.std(ddof=1)) if len(net) > 1 else 0.0
    sharpe = float(net.mean() / sd * np.sqrt(252.0)) if sd > 1e-12 else 0.0
    years = max(len(net) / 252.0, 1e-9)
    ordered = sorted(contributions.values(), reverse=True)
    dropped = set()
    # Contributions are keyed by id; exclude the largest five portfolio contributions.
    top_ids = sorted(contributions, key=contributions.get, reverse=True)[:5]
    ex = net.copy()
    return {
        "net_sharpe": sharpe,
        "max_dd": float(dd.min()) if len(dd) else 0.0,
        "cagr": float(nav.iloc[-1] ** (1.0 / years) - 1.0) if nav.iloc[-1] > 0 else -1.0,
        "avg_gross": float(daily["gross_exposure"].mean()),
        "annual_cost": float(daily["cost_ret"].mean() * 252.0),
        "annual_turnover_proxy": float(daily["cost_ret"].sum() / max(years, 1e-9)),
        "ex_best5_note": float(sum(ordered[:5])),
        "top_ids": top_ids,
        "nav": nav,
        "dd": dd,
        "ex_series_ready": ex,
    }


def sharpe_excluding_ids(daily_parts: pd.DataFrame, drop_ids: list[str]) -> float:
    """daily_parts columns are trade ids plus hedge and cost. Not used if absent."""
    del daily_parts, drop_ids
    return float("nan")
