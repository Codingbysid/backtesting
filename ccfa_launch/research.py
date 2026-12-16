"""Offline starter. Run from repo root with python -m ccfa_launch.research panel.csv OUT."""
from pathlib import Path
import argparse
import numpy as np
import pandas as pd
from src.ccfa_v2_1.relative_value import DEFAULT_PAIRS, causal_rolling_ols_spread, generate_rv_weights

def sharpe(x):
    return x.mean()*np.sqrt(252)/x.std() if x.std()>1e-12 else 0.

def simulate(w, op, cost, borrow, stress=1.):
    """Weights indexed by decision date. Charge terminal exit on its actual open."""
    if not w.index.equals(op.index) or not w.columns.equals(op.columns) or len(w)<3:
        raise ValueError("misaligned or short panel")
    for x in (cost,borrow):
        if not x.index.equals(w.index) or not x.columns.equals(w.columns) or not np.isfinite(x).all().all() or (x<0).any().any():
            raise ValueError("invalid costs")
    if not np.isfinite(w).all().all() or w.abs().sum(axis=1).max()>1.000001 or w.abs().max().max()>.500001:
        raise ValueError("invalid exposure")
    held=w.shift(1,fill_value=0.)
    held.iloc[-1]=0.
    prev=held.shift(1,fill_value=0.)
    delta=(held-prev).abs()
    ret=op.shift(-1)/op-1
    if ((held.ne(0)&~np.isfinite(ret)) | (delta.gt(0)&~np.isfinite(op))).any().any():
        raise ValueError("missing active open, resolve corporate action or delisting")
    days=op.index.to_series().diff().shift(-1).dt.days.fillna(0)
    fees=(delta*cost).sum(axis=1)/1e4
    carry=(-held.clip(upper=0)*borrow).sum(axis=1)*days/365/1e4
    gross=(held*ret).sum(axis=1)
    net=gross-stress*(fees+carry)
    active=held.abs().sum(axis=1)>0
    return pd.DataFrame(dict(net=net,gross=gross,fees=fees,carry=carry,
        entry=(active & ~active.shift(1,fill_value=False)).astype(int),
        fills=delta.gt(1e-10).sum(axis=1),turnover=delta.sum(axis=1))).iloc[1:]

def cap(w):
    return w.div((2*w.abs().max(axis=1)).clip(lower=1),axis=0)

def select(pairs,op,cost,borrow,end):
    # All inputs truncated before scoring. The final two decisions cannot earn returns.
    ranking={}
    for name,w in pairs.items():
        p=simulate(w.iloc[:end],op.iloc[:end],cost.iloc[:end],borrow.iloc[:end],1.5)
        if p.entry.sum()>=5 and p.net.mean()>0:
            ranking[name]=sharpe(p.net)
    return max(sorted(ranking),key=ranking.get,default=None)

def spread(signal, eligible, threshold):
    s=signal.where(eligible)
    good=(s.count(axis=1)>=4)&(s.max(axis=1)>threshold)&(s.min(axis=1)<-threshold)
    long=s.rank(axis=1,method='first',ascending=False).eq(1)
    short=s.rank(axis=1,method='first').eq(1)
    return ((long.astype(float)-short.astype(float))*.5).mul(good,axis=0)

def run(panel,out):
    from src.ccfa_v2_1.challengers import build_all_challengers
    data=pd.read_csv(panel,parse_dates=['date'])
    if data.duplicated(['date','ticker']).any(): raise ValueError('duplicate bars')
    def wide(col):
        return data.pivot(index='date',columns='ticker',values=col).sort_index()
    op,cl,cost,borrow,ok,kind=map(wide,['open','close','bps','borrow_bps','eligible','kind'])
    if len(op)<320 or (op<=0).any().any() or (cl<=0).any().any() or not ok.isin([0,1]).all().all():
        raise ValueError('need 320+ sessions, positive prices and explicit eligibility')
    eligible=ok.eq(1)&cl.notna()&op.notna()
    equity=eligible & kind.eq('stock')
    etf=eligible & kind.eq('etf')
    if equity.sum(axis=1).max()<4 or etf.sum(axis=1).max()<4:
        raise ValueError('need at least four stocks and four ETFs')
    def centered(x,mask):
        x=x.where(mask)
        return x.sub(x.median(axis=1),axis=0)
    r=cl.pct_change(fill_method=None)
    vol=r.rolling(20).std().shift(1).replace(0,np.nan)
    gap=op/cl.shift(1)-1
    # Same-day opening gap is observed by close. Execution is next session.
    books={
        'reversal':spread(-centered(r,equity)/vol,equity,1.25),
        'gap':spread(-centered(gap,equity)/vol,equity,1.0),
        'momentum':spread(centered(cl.shift(5)/cl.shift(65)-1,equity),equity,.06),
        'sector':spread(-centered(cl/cl.shift(5)-1,etf),etf,.02),
    }
    if 'SPY' in cl:
        spyvol=r.SPY.rolling(20).std()
        high=spyvol>spyvol.shift(1).rolling(126).quantile(.75)
        books['vol_regime']=spread(-centered(r,etf)/vol,etf,1.).mul(high,axis=0)
    fields=['news_z','buoy_phys_z','buoy_staleness_days']
    scores=data[data.ticker=='FRO'].set_index('date')[fields].reindex(op.index)
    if scores.news_z.notna().sum()<100 or scores.buoy_phys_z.notna().sum()<100:
        raise ValueError('insufficient real CCFA scores')
    scores['buoy_staleness_days']=scores.buoy_staleness_days.fillna(999)
    def expand(x):
        if not set(x.columns)<=set(cl.columns): raise ValueError('missing universe')
        return x.reindex(columns=cl.columns,fill_value=0.)
    cc=build_all_challengers(scores)
    base=expand(cc['A_production'][0])
    moderate=expand(cc['D_moderate_h3'][0])
    basket=base.copy()
    fade=base.USO.lt(0)
    basket.loc[fade,['FRO','DHT','TNK','INSW']]=.125
    if not basket.columns.equals(op.columns): raise ValueError('missing crude tickers')
    pairs={}
    for a,b,_ in DEFAULT_PAIRS:
        z=causal_rolling_ols_spread(cl[a],cl[b])
        pairs[a+'_'+b]=cap(expand(generate_rv_weights(z,a,b)))
    for w in [base,moderate,basket,*pairs.values()]:
        if (w.ne(0)&~eligible).any().any(): raise ValueError('unavailable requested position')
    rv=base*0
    log=[]
    for start in range(252,len(op)-2,63):
        end=start-10
        winner=select(pairs,op,cost,borrow,end)
        log.append([op.index[end-1],op.index[start],winner or 'cash'])
        if winner:
            chosen=pairs[winner].iloc[start:start+63].copy()
            # Avoid buying a pair already mid-episode at a selection boundary.
            if pairs[winner].iloc[start-1].abs().sum()>0:
                chosen.loc[chosen.abs().sum(axis=1).eq(0).cumsum().eq(0)]=0.
            rv.iloc[start:start+len(chosen)]=chosen
    sleeves={**books,'rv':rv,'ccfa':base}
    books.update(ccfa=base,rv=rv,P2=.8*base+.2*rv,P3=.7*base+.3*rv,
        P4=.8*basket+.2*rv,P5=.7*basket+.3*rv,P6=.7*moderate+.3*rv,
        diversified=sum(sleeves.values())/len(sleeves))
    out=Path(out)
    out.mkdir(parents=True,exist_ok=False)
    pd.DataFrame(log,columns=['train_through','decision_start','pair']).to_csv(out/'selection.csv',index=False)
    rows=[]
    for name,w in books.items():
        def replay(k):
            return simulate(w.iloc[252:],op.iloc[252:],cost.iloc[252:],borrow.iloc[252:],k)
        p=replay(1)
        weekly=p.entry.resample('W-FRI').sum()
        eq=(1+p.net).cumprod()
        dd=(eq/eq.cummax().clip(lower=1)-1).min()
        rows.append(dict(book=name,entries=p.entry.sum(),weeks=len(weekly),entries_week=weekly.mean(),
            zero_week_share=weekly.eq(0).mean(),two_three_share=weekly.between(2,3).mean(),
            fills=p.fills.sum(),net_sr=sharpe(p.net),sr_150=sharpe(replay(1.5).net),
            sr_200=sharpe(replay(2).net),max_dd=dd))
        p.to_csv(out/(name+'_path.csv'))
        weekly.to_csv(out/(name+'_weekly.csv'))
    result=pd.DataFrame(rows)
    result.to_csv(out/'comparison.csv',index=False)
    print(result.to_string(index=False))
    print('Exploratory only. Entries count portfolio transitions from flat. No promotion decision.')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('panel')
    parser.add_argument('new_output_directory')
    a=parser.parse_args()
    run(a.panel,a.new_output_directory)
