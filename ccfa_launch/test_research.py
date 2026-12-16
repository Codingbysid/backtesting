import numpy as np
import pandas as pd
import pytest
from .research import run, simulate, select

def fixture():
    i=pd.bdate_range('2020-01-01',periods=40)
    w=pd.DataFrame(0.,index=i,columns=['A','B'])
    w.iloc[::3]=[.5,-.5]
    return w,w*0+100,w*0+15,w*0

def test_fees_and_entries():
    w,o,c,b=fixture()
    w.iloc[:]=0
    w.iloc[:4]=[.5,-.5]
    p=simulate(w,o,c,b)
    assert p.entry.sum()==1 and p.fills.sum()==4
    assert p.net.sum()==pytest.approx(-.003)
    assert p.entry.resample("W-FRI").sum().eq(0).any()
    w.iloc[-3]=[.5,-.5]
    assert simulate(w,o,c,b).fees.sum()==pytest.approx(.006)

def test_future():
    w,o,c,b=fixture()
    o.iloc[2::3,0]=104
    pairs={'up':w,'down':-w}
    assert select(pairs,o,c,b,25)=='up'
    o.iloc[25:,0]=1
    assert select(pairs,o,c,b,25)=='up'

def test_missing():
    w,o,c,b=fixture()
    o.iloc[1,0]=np.nan
    with pytest.raises(ValueError): simulate(w,o,c,b)

def test_run(tmp_path):
    rng=np.random.default_rng(7)
    days=pd.bdate_range('2020-01-01',periods=425)
    frames=[]
    for t in 'FRO STNG ASC TRMD DHT TNK INSW USO SPY XLE XLK XLF'.split():
        price=50*np.exp(rng.normal(0,.02,len(days)).cumsum())
        frames.append(pd.DataFrame(dict(date=days,ticker=t,open=price,close=price*np.exp(rng.normal(0,.01,len(days))),
            bps=15,borrow_bps=200,eligible=1,kind='etf' if t in ['USO','SPY','XLE','XLK','XLF'] else 'stock',
            news_z=rng.normal(size=len(days)),buoy_phys_z=rng.normal(size=len(days)),buoy_staleness_days=0)))
    panel=tmp_path/'demo.csv'
    pd.concat(frames).to_csv(panel,index=False)
    out=tmp_path/'demo'
    run(panel,out)
    r=pd.read_csv(out/'comparison.csv')
    assert len(r)==13 and r.net_sr.notna().all()
    assert (r.entries/r.weeks-r.entries_week).abs().max()<1e-10
