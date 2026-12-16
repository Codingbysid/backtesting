"""Run at repository root. No downloads, broker access or production writes."""
import argparse
import hashlib
import json
from pathlib import Path
import pandas as pd
import numpy as np

REPORT = Path("reports/event_alpha")
CACHE = Path("outputs/event_alpha")
S1, S2 = "S1_form4_cluster", "S2_abn_vol_cont"


def audit(folder=REPORT):
    trades = pd.read_csv(folder/"TRADE_LEDGER.csv", parse_dates=["entry_date"])
    saved = pd.read_csv(folder/"WEEKLY_DISTRIBUTION.csv").set_index("week")
    if trades.trade_id.duplicated().any() or saved.index.has_duplicates:
        raise ValueError("duplicate ID or week")
    monday = pd.to_datetime(saved.index + "-1", format="%G-W%V-%u")
    if not monday.equals(pd.date_range(monday.min(), monday.max(), freq="W-MON")):
        raise ValueError("missing or unordered calendar weeks")
    by = pd.crosstab(trades.entry_date.dt.strftime("%G-W%V"), trades.sleeve)
    by = by.reindex(saved.index, fill_value=0)
    if (by.sum().sum() != len(trades) or not by.eq(saved[by.columns]).all().all()
            or not by.sum(axis=1).eq(saved.total_entries).all()):
        raise ValueError("weekly reconciliation failed")
    by["S1_S2_inside_original"] = by[S1] + by[S2]
    by["original"] = saved.total_entries
    return pd.DataFrame({"lots": by.sum(), "weeks":len(by), "per_week":by.mean(),
                         "zero_weeks":by.eq(0).sum(), "weeks_2_3":by.isin([2,3]).sum()})


def books(panels, purchases):
    from src.event_alpha.signals import generate_form4_cluster_events, generate_abnormal_volume_events
    from src.event_alpha.config import SECTOR_TO_ETF
    one = generate_form4_cluster_events(purchases, panels["eligible"], min_insiders=2,
        cluster_window_days=10, min_cluster_usd=100000., hold_bars=20, sleeve_name=S1)
    two = generate_abnormal_volume_events(panels, vol_z_thresh=2.5, min_ret_1d=.02,
                                         hold_bars=10, sleeve_name=S2)
    # Both challengers filter the original candidate stream after its existing cooldown.
    close = panels["close"]
    r = close.pct_change(fill_method=None)
    trend = close.SPY > close.SPY.shift(1).rolling(200).mean()
    def relative(e):
        etf = SECTOR_TO_ETF.get(e.sector)
        return etf in r and r.at[e.signal_date,e.ticker] - r.at[e.signal_date,etf] >= .02
    return {"S1": one, "S2": two, "base": one+two,
            "sector": one+[e for e in two if relative(e)],
            "trend": one+[e for e in two if trend.at[e.signal_date]]}


def difference(x, y, block=20, draws=2000):
    if not x.index.equals(y.index):
        raise ValueError("unpaired returns")
    rng = np.random.default_rng(42)
    a = np.column_stack((x,y))
    def sr(z):
        sd=z.std(axis=0,ddof=1)
        return np.divide(z.mean(axis=0)*np.sqrt(252),sd,out=np.zeros(2),where=sd>1e-12)
    diffs=[]
    for _ in range(draws):
        starts=rng.integers(len(a),size=(len(a)+block-1)//block)
        idx=(starts[:,None]+np.arange(block)).ravel()[:len(a)]%len(a)
        s=sr(a[idx])
        diffs.append(s[0]-s[1])
    return np.quantile(diffs,[.025,.975])


def run(out, cache=CACHE):
    from src.event_alpha.config import EventAlphaConfig
    from src.event_alpha.data_loader import fetch_or_load_event_ohlcv
    from src.event_alpha.sec_form4 import load_or_build_form4_purchases
    from src.event_alpha.portfolio import simulate_overlapping_events
    from src.event_alpha.validation import purged_walk_forward_folds
    from src.event_alpha.frequency import compute_weekly_distribution, in_target
    prices=cache/"ohlcv_2016_2026.parquet"
    filings=cache/"sec_form4_purchases_2016_2026.parquet"
    for f in [prices,filings]:
        if not f.is_file():
            raise FileNotFoundError(f"Missing {f}. No downloads attempted.")
    cfg=EventAlphaConfig()
    panels,_=fetch_or_load_event_ohlcv(cfg,cache_path=prices)
    op=panels["open"]
    data,_=load_or_build_form4_purchases(cfg,op.index,cache_path=filings)
    candidates=books(panels,data)
    out.mkdir(parents=True,exist_ok=False)
    manifest={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in [prices,filings]}
    manifest.update(last_form4=str(data.signal_date.max()), first_session=str(op.index.min()),
                    last_session=str(op.index.max()), retrospective=True)
    (out/"manifest.json").write_text(json.dumps(manifest,indent=2))
    daily={}
    rows=[]
    for name, events in candidates.items():
        def sim(**kwargs):
            return simulate_overlapping_events(events,op,cfg,**kwargs)
        full=sim()
        t=full["trades"]
        d=full["daily"]
        # The original simulator treats missing held opens as zero return.
        # Abort rather than report an unpriced position.
        for lot in t.itertuples():
            px=op.loc[lot.entry_date:lot.exit_date,lot.ticker]
            if px.empty or not (np.isfinite(px)&px.gt(0)).all():
                raise ValueError(f"Unpriced position {name} {lot.trade_id}")
        weekly=compute_weekly_distribution(t,d.index)
        if weekly.total_entries.sum()!=d.new_entries.sum():
            raise ValueError("funded count differs from daily ledger")
        daily[name]=d.net_ret
        wf=purged_walk_forward_folds(events,op,cfg,max_hold_bars=20)
        pos=wf.net_sharpe.gt(0).mean() if not wf.empty else np.nan
        m=full["metrics"]
        stress=sim(cost_multiplier=1.5)["metrics"]["net_sharpe"]
        freq=in_target(len(t),len(weekly))
        risk=(m["net_sharpe"]>=1.4 and m["max_dd_pct"]>=-12 and m["expectancy_bps"]>0
              and stress>0 and pos>=.75)
        rows.append(dict(book=name,trades=len(t),weekly=len(t)/len(weekly),
            zero_share=weekly.total_entries.eq(0).mean(),band_share=weekly.total_entries.between(2,3).mean(),
            net_sr=m["net_sharpe"],dd_pct=m["max_dd_pct"],bps=m["expectancy_bps"],
            stress_sr=stress,double_sr=sim(cost_multiplier=2.)["metrics"]["net_sharpe"],
            delayed_sr=sim(delay_bars=1)["metrics"]["net_sharpe"],
            recent_sr=sim(eval_start=cfg.frozen_eval_start)["metrics"]["net_sharpe"],
            positive_folds=pos,frequency_pass=freq,performance_pass=bool(risk),
            all_six=bool(freq and risk)))
        for label,frame in [('ledger',t),('weekly',weekly),('folds',wf)]:
            frame.to_csv(out/f"{name}_{label}.csv",index=False)
    pd.DataFrame(daily).to_csv(out/"daily.csv")
    for row in rows:
        lo,hi=difference(daily[row["book"]],daily["base"])
        row.update(delta_sr_low=lo,delta_sr_high=hi)
    result=pd.DataFrame(rows)
    result.to_csv(out/"comparison.csv",index=False)
    print(result.round(4).to_string(index=False))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,help="New directory for full offline experiment")
    args=p.parse_args()
    print("Attribution inside original combined book only")
    print(audit().round(4).to_string())
    if args.out:
        run(args.out)
