"""Independent overlapping-position portfolio engine with strict Next-Open execution and caps."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from src.event_alpha.frequency import weeks, in_target
from src.event_alpha.config import EventAlphaConfig
from src.event_alpha.signals import EventCandidate


@dataclass
class _OpenLot:
    trade_id: str
    sleeve: str
    ticker: str
    sector: str
    signal_date: pd.Timestamp
    entry_date: pd.Timestamp
    entry_idx: int
    exit_idx: int
    weight: float
    entry_open: float
    cum_gross_factor: float = 1.0
    score: float = 0.0
    reason: str = ""


def simulate_overlapping_events(
    events: list[EventCandidate],
    opens: pd.DataFrame,
    cfg: EventAlphaConfig,
    cost_multiplier: float = 1.0,
    delay_bars: int = 0,
    nominal_lot_weight: float = 1.0 / 12.0,
    eval_start: str | None = None,
    eval_end: str | None = None,
) -> dict[str, Any]:
    """
    Simulate independent overlapping event lots sequentially on daily Next-Open bars.

    Rules:
      - Decision generated at close `t` (`signal_date`) enters at `open[pos(t) + 1 + delay_bars]`
        and holds until `open[entry_idx + hold_bars]` (liquidated at final bar if reaching end).
      - Hard portfolio constraints enforced before admitting any new lot at entry bar:
          * Long-only (`weight > 0`)
          * Active concurrent lots < `cfg.max_concurrent_positions` (15)
          * Gross exposure <= `cfg.max_gross_exposure` (1.00)
          * Single position weight <= `cfg.max_position_weight` (0.10)
          * Sector exposure <= `cfg.max_sector_exposure` (0.30)
          * At most 1 active lot per `(sleeve, ticker)` at a time (no pyamid inflation)
      - Cost model: `cost_multiplier * cfg.one_way_cost_bps / 10_000` charged on entry open
        and on exit open (`2x` one-way round-trip).
    """
    cal = pd.DatetimeIndex(opens.index).sort_values().unique()
    if eval_start is not None:
        cal = cal[cal >= pd.Timestamp(eval_start)]
    if eval_end is not None:
        cal = cal[cal <= pd.Timestamp(eval_end)]
    opens_work = opens.loc[cal]

    dates = list(opens_work.index)
    n_bars = len(dates)
    if n_bars < 3:
        raise ValueError("Insufficient bars for Next-Open simulation")

    date_to_pos = {d: i for i, d in enumerate(dates)}
    # Group events by resolved entry_idx
    events_by_entry: dict[int, list[EventCandidate]] = {}
    skipped_unaligned = 0
    for ev in events:
        sig_dt = pd.Timestamp(ev.signal_date).normalize()
        if sig_dt not in date_to_pos:
            skipped_unaligned += 1
            continue
        ent_i = date_to_pos[sig_dt] + 1 + delay_bars
        if ent_i >= n_bars - 1 or ev.ticker not in opens_work.columns:
            skipped_unaligned += 1
            continue
        events_by_entry.setdefault(ent_i, []).append(ev)

    open_arr = opens_work.to_numpy(dtype=float)
    col_idx = {c: j for j, c in enumerate(opens_work.columns)}

    lot_weight_target = min(float(nominal_lot_weight), float(cfg.max_position_weight))
    one_way_cost = float(cost_multiplier) * float(cfg.one_way_cost_bps) / 10_000.0

    active_lots: list[_OpenLot] = []
    closed_trades: list[dict[str, Any]] = []
    daily_rows: list[dict[str, Any]] = []
    trade_seq = 0
    rejected_capacity = 0

    for i in range(n_bars):
        dt = dates[i]

        # 1. Exit lots maturing at open[i] (or force-close on final bar)
        exiting: list[_OpenLot] = []
        staying: list[_OpenLot] = []
        for lot in active_lots:
            if i >= lot.exit_idx or i == n_bars - 1:
                exiting.append(lot)
            else:
                staying.append(lot)

        exit_cost_drag = 0.0
        for lot in exiting:
            j = col_idx[lot.ticker]
            ex_open = float(open_arr[i, j])
            exit_cost_drag += lot.weight * one_way_cost
            gross_trade = lot.cum_gross_factor - 1.0
            cost_trade = 2.0 * one_way_cost
            net_trade = gross_trade - cost_trade
            closed_trades.append(
                {
                    "trade_id": lot.trade_id,
                    "sleeve": lot.sleeve,
                    "ticker": lot.ticker,
                    "sector": lot.sector,
                    "signal_date": str(lot.signal_date.date()),
                    "entry_date": str(lot.entry_date.date()),
                    "exit_date": str(dt.date()),
                    "hold_bars": int(i - lot.entry_idx),
                    "weight": round(lot.weight, 6),
                    "entry_open": round(lot.entry_open, 4),
                    "exit_open": round(ex_open, 4),
                    "score": round(lot.score, 4),
                    "gross_ret": gross_trade,
                    "cost_ret": cost_trade,
                    "net_ret": net_trade,
                    "reason": lot.reason,
                }
            )
        active_lots = staying

        # 2. Enter new candidate lots at open[i] (not on final liquidation bar)
        entry_cost_drag = 0.0
        new_entries = 0
        if i < n_bars - 1 and i in events_by_entry:
            cands = sorted(
                events_by_entry[i],
                key=lambda e: (-e.score, e.sleeve, e.ticker),
            )
            for ev in cands:
                if len(active_lots) >= cfg.max_concurrent_positions:
                    rejected_capacity += 1
                    continue
                if any(l.sleeve == ev.sleeve and l.ticker == ev.ticker for l in active_lots):
                    continue
                j = col_idx[ev.ticker]
                ent_open = float(open_arr[i, j])
                if not np.isfinite(ent_open) or ent_open <= 0.0:
                    continue

                cur_gross = sum(l.weight for l in active_lots)
                cur_ticker = sum(l.weight for l in active_lots if l.ticker == ev.ticker)
                cur_sector = sum(l.weight for l in active_lots if l.sector == ev.sector)

                headroom = min(
                    cfg.max_gross_exposure - cur_gross,
                    cfg.max_position_weight - cur_ticker,
                    cfg.max_sector_exposure - cur_sector,
                    lot_weight_target,
                )
                if headroom + 1e-9 < lot_weight_target * 0.5:
                    rejected_capacity += 1
                    continue
                w = round(float(headroom), 6)

                trade_seq += 1
                ex_i = min(i + ev.hold_bars, n_bars - 1)
                lot = _OpenLot(
                    trade_id=f"{ev.sleeve}#{trade_seq:05d}",
                    sleeve=ev.sleeve,
                    ticker=ev.ticker,
                    sector=ev.sector,
                    signal_date=ev.signal_date,
                    entry_date=dt,
                    entry_idx=i,
                    exit_idx=ex_i,
                    weight=w,
                    entry_open=ent_open,
                    score=ev.score,
                    reason=ev.reason,
                )
                active_lots.append(lot)
                entry_cost_drag += w * one_way_cost
                new_entries += 1

        # Verify hard constraints after entries
        gross_now = sum(l.weight for l in active_lots)
        assert gross_now <= cfg.max_gross_exposure + 1e-9
        assert len(active_lots) <= cfg.max_concurrent_positions

        # 3. Realize return from open[i] -> open[i+1] across currently active lots
        gross_bar = 0.0
        if i < n_bars - 1 and active_lots:
            for lot in active_lots:
                j = col_idx[lot.ticker]
                o0 = float(open_arr[i, j])
                o1 = float(open_arr[i + 1, j])
                if np.isfinite(o0) and o0 > 0 and np.isfinite(o1) and o1 > 0:
                    r_t = o1 / o0 - 1.0
                else:
                    r_t = 0.0
                gross_bar += lot.weight * r_t
                lot.cum_gross_factor *= 1.0 + r_t

        cost_bar = entry_cost_drag + exit_cost_drag
        net_bar = gross_bar - cost_bar
        daily_rows.append(
            {
                "date": dt,
                "gross_ret": gross_bar,
                "cost_ret": cost_bar,
                "net_ret": net_bar,
                "gross_exposure": gross_now,
                "active_positions": len(active_lots),
                "new_entries": new_entries,
            }
        )

    daily_df = pd.DataFrame(daily_rows).set_index("date")
    trades_df = pd.DataFrame(closed_trades)

    net_r = daily_df["net_ret"].astype(float)
    nav = (1.0 + net_r).cumprod()
    peak = nav.cummax()
    dd = nav / peak - 1.0
    sd = float(net_r.std(ddof=1)) if len(net_r) > 1 else 0.0
    ann_sr = float(net_r.mean() / sd * np.sqrt(252.0)) if sd > 1e-12 else 0.0
    years = max(len(net_r) / 252.0, 1e-6)
    cagr = float(nav.iloc[-1] ** (1.0 / years) - 1.0) if nav.iloc[-1] > 0 else -1.0

    n_weeks = len(weeks(daily_df.index))
    if int(daily_df["new_entries"].sum()) != len(trades_df):
        raise ValueError("Funded entries do not reconcile to completed lots")
    trades_per_week = len(trades_df) / n_weeks
    expectancy_bps = float(trades_df["net_ret"].mean() * 10_000.0) if not trades_df.empty else 0.0
    win_rate = float((trades_df["net_ret"] > 0).mean() * 100.0) if not trades_df.empty else 0.0

    return {
        "daily": daily_df,
        "trades": trades_df,
        "metrics": {
            "n_bars": int(len(net_r)),
            "n_trades": int(len(trades_df)),
            "trades_per_year": round(float(len(trades_df) / years), 2),
            "calendar_weeks": n_weeks,
            "frequency_pass": in_target(len(trades_df), n_weeks),
            "trades_per_week": round(trades_per_week, 3),
            "net_sharpe": round(ann_sr, 4),
            "cagr_pct": round(cagr * 100.0, 2),
            "max_dd_pct": round(float(dd.min()) * 100.0, 2),
            "win_rate_pct": round(win_rate, 2),
            "expectancy_bps": round(expectancy_bps, 2),
            "avg_gross_pct": round(float(daily_df["gross_exposure"].mean() * 100.0), 2),
            "max_concurrent": int(daily_df["active_positions"].max()),
            "rejected_capacity": int(rejected_capacity),
            "skipped_unaligned": int(skipped_unaligned),
        },
    }
