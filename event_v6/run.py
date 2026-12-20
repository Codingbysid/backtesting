"""Offline V6 research. Run from the backtesting root with python -m event_v6.run."""
import argparse
from bisect import bisect_left, bisect_right, insort
from collections import defaultdict
from dataclasses import replace
from itertools import groupby
from pathlib import Path
import hashlib
import json
import numpy as np
import pandas as pd
from scripts.event_alpha import run_v5_alpha as v

CFG = v.EventAlphaConfig()
A = 'A_V5A'
B = 'B_refresh_gap'


def rank(events):
    """Prior candidates only. Neutral prior until 20 scores. Ties get midrank."""
    hist = defaultdict(list)
    result = []
    for _, group in groupby(v._sort_events(events), key=lambda e:e.signal_date):
        day = list(group)
        for e in day:
            h = hist[e.sleeve]
            if not np.isfinite(e.score):
                raise ValueError("invalid signal score")
            q = .5 if len(h)<20 else (bisect_left(h,e.score)+bisect_right(h,e.score))/(2*len(h))
            result.append(replace(e,score=q))
        for e in day:
            insort(hist[e.sleeve],e.score)
    return v._sort_events(result)


def gates(n,weeks,sr,cagr,dd,expectancy,stress):
    band = 3*weeks <= 2*n <= 4*weeks and weeks>0
    minimum = 2*n >= 3*weeks and weeks>0
    performance = sr>=1.50 and cagr>=.10 and -.15<=dd<=0 and expectancy>0 and stress>0
    return dict(in_band=band,minimum_met=minimum,return_15=cagr>=.15,
                all_strict=band and performance,all_minimum=minimum and performance)


def variants(p,old,new,earn,u,mapping):
    small = p['eligible']
    names = small.columns
    local = new.loc[new.ticker.isin(names)]
    old1 = v.generate_s1_insider_60d(old,small,hold_bars=60)
    s1 = v.generate_s1_v5(local,small,v.TICKER_TO_SECTOR,hold_bars=60)
    gap = v.generate_s2_pead_gap_events(p,hold_bars=20)
    old4 = v.generate_s4_mom_pullback_events(p,hold_bars=20)
    s4 = v.generate_s4_v5(p,v.TICKER_TO_SECTOR,hold_bars=20)
    def signature(seq):
        return sorted((e.signal_date,e.ticker,e.sector,e.sleeve,e.hold_bars,round(e.score,10)) for e in seq)
    if signature(old4)!=signature(s4) or signature(v.generate_s1_insider_60d(local,small,hold_bars=60))!=signature(s1):
        raise ValueError("S4 or S1 generators differ. Isolate generator drift before attribution.")
    s2 = v.generate_s2_earnings_events(p,earn[earn.ticker.isin(names)],v.TICKER_TO_SECTOR,hold_bars=20)
    if not all([old1,s1,gap,s4,s2]):
        raise ValueError("Empty reference sleeve. Inspect caches.")
    # Preserve original S1 eligibility and prices. Append only incremental issuers.
    extra = u['eligible'].columns.difference(names)
    extra1 = v.generate_s1_v5(new[new.ticker.isin(extra)],u['eligible'][extra],mapping,hold_bars=60)
    if not extra1:
        raise ValueError("No incremental S1 candidates")
    hybrid = dict(p)
    for col in ('close','open'):
        hybrid[col] = p[col].join(u[col][extra],how='left')
    r = p['close'].pct_change(fill_method=None)
    vol = r.shift(1).rolling(20).std()
    sector, scaled = [], []
    for e in s2:
        t,k = e.signal_date,e.ticker
        etf = v.SECTOR_TO_ETF[e.sector]
        excess = r.at[t,k]-r.at[t,etf]
        if excess>=.02:
            sector.append(e)
        if np.isfinite(vol.at[t,k]) and vol.at[t,k]>0 and excess>=1.5*vol.at[t,k]:
            scaled.append(e)
    common = s1+s4
    base = common+s2
    raw = {A:(p,base), 'anchor':(p,old1+gap+old4), B:(p,common+gap),
           'C_percentile':(p,rank(base)), 'D_S1_only_expansion':(hybrid,base+extra1),
           'E_sector':(p,common+sector), 'F_sector_vol':(p,common+scaled)}
    return {k:(panel,v._sort_events(ev)) for k,(panel,ev) in raw.items()}


def reconcile(bundle,opens,mult):
    """Per-lot daily portfolio return contributions, in starting NAV dollars per $1."""
    daily=bundle['replay']['daily']
    net=daily.net_ret.to_numpy()
    if not daily.index.equals(opens.index) or not np.isfinite(net).all():
        raise ValueError("invalid path")
    wealth=np.cumprod(1+net)
    prior=np.r_[1.,wealth[:-1]]
    reconstructed=np.zeros(len(net))
    scale=daily.scale.to_numpy()
    rows=[]
    for lot in bundle['plans']:
        i,j=lot.entry_idx,lot.exit_idx
        # V5 expanded panels are stored as float32. Replay promotes each open with
        # float() before the return, so reconstruction must use the same float64 prices.
        px=opens[lot.ticker].iloc[i:j+1].to_numpy(dtype=float)
        if not np.isfinite(px).all() or (px<=0).any() or j<=i:
            raise ValueError(f"unpriced active lot {lot.trade_id}")
        w=lot.base_weight*scale[i:j]
        if not np.isfinite(w).all() or w[0]<=0:
            raise ValueError("invalid applied weight")
        fees=np.abs(np.diff(np.r_[0.,w,0.]))*CFG.one_way_cost_bps*mult/10000
        contributions=np.r_[w*(px[1:]/px[:-1]-1),0.]-fees
        reconstructed[i:j+1]+=contributions
        rows.append(dict(trade_id=lot.trade_id,sleeve=lot.sleeve,ticker=lot.ticker,
                         sector=lot.sector,entry=opens.index[i],exit=opens.index[j],capital_days=w.sum(),
                         entry_weight=w[0],net_on_entry_notional=contributions@prior[i:j+1]/(prior[i]*w[0]),
                         fees_initial_nav=fees@prior[i:j+1],net_initial_nav=contributions@prior[i:j+1],
                         net_entry_nav=contributions@prior[i:j+1]/prior[i]))
    np.testing.assert_allclose(reconstructed,net,atol=1e-10,rtol=0)
    lots=pd.DataFrame(rows)
    if lots.empty:
        raise ValueError("no funded events")
    np.testing.assert_allclose(lots.net_initial_nav.sum(),wealth[-1]-1,atol=1e-9)
    return lots


def drawdown(net):
    nav=(1+net).cumprod()
    return (nav/nav.cummax().clip(lower=1)-1).min()


def evaluate(p,events):
    paths={}
    for tag,mult,delay in [('net',1,0),('stress',1.5,0),('double',2,0),('delay',1,1)]:
        b=v._replay_long(events,p,CFG,.08,cost_multiplier=mult,delay_bars=delay)
        lots=reconcile(b,p['open'],mult)
        paths[tag]=b['replay']['daily'].net_ret
        if tag=='net':
            rejected=b["sim"]["metrics"]["rejected_capacity"]
            ledger=lots
            weekly=v.compute_weekly_distribution(b['sim']['trades'],p['open'].index)
    n=len(ledger)
    counts=weekly.total_entries
    if n!=counts.sum():
        raise ValueError('ledger mismatch')
    x=paths['net']
    sr=v._sharpe(x)
    dd=drawdown(x)
    growth=v._cagr(x)
    exp=ledger.net_on_entry_notional.mean()
    stress=v._sharpe(paths['stress'])
    result=dict(rejected_capacity=rejected,candidates=len(events),lots=n,weeks=len(weekly),rate=n/len(weekly),
                zero_share=counts.eq(0).mean(),one_two_share=counts.between(1,2).mean(),
                net_sr=sr,cagr=growth,max_dd=dd,expectancy_bps=exp*10000,contribution_bps=ledger.net_entry_nav.mean()*10000,
                stress_sr=stress,double_sr=v._sharpe(paths['double']),delay_sr=v._sharpe(paths['delay']),
                recent_sr=v._sharpe(x.loc['2025-01-01':]),
                **gates(n,len(weekly),sr,growth,dd,exp,stress))
    return result,ledger,weekly,x


def paired(a,b):
    if not a.index.equals(b.index):
        raise ValueError('different calendars')
    rng=np.random.default_rng(42)
    n=len(a)
    both=np.column_stack([a,b])
    diff=[]
    for _ in range(2000):
        starts=rng.integers(0,n,size=(n+19)//20)
        z=both[((starts[:,None]+np.arange(20))%n).ravel()[:n]]
        diff.append(v._sharpe(z[:,0])-v._sharpe(z[:,1]))
    return np.quantile(diff,[.025,.975])


def load():
    old,wide=v.V4_CACHE,v.OUT_DIR
    files=[old/'ohlcv_2016_2026.parquet',old/'sec_form4_purchases_2016_2026.parquet',
           wide/'universe_sp500.csv',wide/'ohlcv_sp500_2016_2026.parquet',
           wide/'sec_form4_purchases.parquet',wide/'earnings_8k.parquet']
    missing=[str(f) for f in files if not f.is_file()]
    if missing:
        raise FileNotFoundError('Missing offline inputs: '+', '.join(missing))
    p,_=v.fetch_or_load_event_ohlcv(CFG,cache_path=files[0])
    members,_=v.load_or_build_universe(files[2])
    u,_=v.fetch_or_load_v5_ohlcv(members.ticker.astype(str).tolist(),CFG,cache_path=files[3])
    # V5_0 and V5_A were evaluated on the 121-name cache. That cache has no valid
    # SPY bar on 2026-12-15, so its session calendar ends on 2026-12-14. The wider
    # V5 cache keeps 2026-12-15. Require the 121 sessions to be present, map
    # earnings on the wider V5 calendar exactly as V5_A did, then score every book
    # on the 121 calendar so paired comparisons share one path.
    missing = p['open'].index.difference(u['open'].index)
    if len(missing):
        raise ValueError('V5 calendar is missing 121 sessions: '+', '.join(str(d.date()) for d in missing[:5]))
    earnings=v.load_earnings_8k(u['open'].index,files[5])
    eval_idx = p['open'].index
    u['eligible']=v.apply_date_added_filter(u['eligible'],members).reindex(eval_idx).fillna(False).astype(bool)
    for col in ('open','close','high','low','volume'):
        u[col]=u[col].reindex(eval_idx)
    new=pd.read_parquet(files[4])
    new=new[new.ticker.isin(u['eligible'].columns)]
    original,_=v.load_or_build_form4_purchases(CFG,p["open"].index,cache_path=files[1])
    return variants(p,original,new,earnings,u,v.ticker_sector_map(members)),files


def main(out):
    books,files=load()
    out.mkdir(parents=True,exist_ok=False)
    (out/'inputs.json').write_text(json.dumps({str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in files},indent=2))
    controls={A:(1168,.9979,.0899,-.1334),'anchor':(1043,.9889,.0888,-.1123)}
    rows=[]
    daily={}
    for name,(p,ev) in books.items():
        print('Evaluating',name,flush=True)
        m,l,w,d=evaluate(p,ev)
        if name in controls:
            n,s,c,dd=controls[name]
            if (m['lots']!=n or m['weeks']!=572 or abs(m['net_sr']-s)>.0006
                    or abs(m['cagr']-c)>.0002 or abs(m['max_dd']-dd)>.0002):
                raise ValueError(f'Baseline drift for {name}: {m}')
        keys=['sleeve','ticker','entry']
        if name==A:
            baseline=l[keys].copy()
        changes=baseline.merge(l[keys],how='outer',on=keys,indicator=True,validate='one_to_one')
        m['added_vs_A']=int((changes._merge=='right_only').sum())
        m['dropped_vs_A']=int((changes._merge=='left_only').sum())
        changes[changes._merge!='both'].to_csv(out/f'{name}_changes.csv',index=False)
        pd.DataFrame([vars(e) for e in ev]).to_csv(out/f'{name}_candidates.csv',index=False)
        summary=l.groupby('sleeve').agg(lots=('ticker','size'),capital_days=('capital_days','sum'),
                pnl=('net_initial_nav','sum'),fees=('fees_initial_nav','sum'),
                avg_return=('net_on_entry_notional','mean'))
        summary['capital_share']=summary.capital_days/summary.capital_days.sum()
        summary.to_csv(out/f'{name}_sleeves.csv')
        l.to_csv(out/f'{name}_lots.csv',index=False)
        w.to_csv(out/f'{name}_weeks.csv',index=False)
        daily[name]=d
        rows.append(dict(book=name,**m))
    df=pd.DataFrame(rows).set_index('book')
    for name in daily:
        ref={'anchor':'anchor',B:'anchor',A:B}.get(name,A)
        lo,hi=paired(daily[name],daily[ref])
        df.loc[name,'reference']=ref
        df.loc[name,'delta_sr']=df.loc[name,'net_sr']-df.loc[ref,'net_sr']
        df.loc[name,'ci_low']=lo
        df.loc[name,'ci_high']=hi
    pd.DataFrame(daily).to_csv(out/'daily.csv')
    df.to_csv(out/'comparison.csv')
    print(df.round(4).to_string())


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--out',type=Path,default=Path('outputs/event_v6/run_001'))
    main(cli.parse_args().out)
