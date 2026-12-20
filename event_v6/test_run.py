import pytest
import numpy as np
import pandas as pd
from src.event_alpha.signals import EventCandidate
from .run import rank,gates,drawdown,evaluate,v,paired

dates=pd.bdate_range('2024-01-02',periods=320)
def event(i,score=.1,sleeve='S2',ticker='XOM'):
    return EventCandidate(sleeve,ticker,'Energy',dates[i],10,score,'test')

def test_rank():
    history=[event(i,.01*i) for i in range(20)]+[event(i,2,'S4') for i in range(20)]
    cohort=[event(20,.2),event(20,.1,ticker='CVX'),event(20,1.5,'S4')]
    result=rank(history+cohort)
    assert result[0].score==.5
    assert [e.score for e in result[-3:]]==[1,.525,0]
    assert rank([event(21,100)]+history+cohort[::-1])[:-1]==result

def test_limits():
    def check(n): return gates(n,100,1.5,.10,-.15,.001,.01)
    assert check(150)['all_strict'] and check(200)['all_strict']
    assert check(201)['all_minimum'] and not check(201)['all_strict']
    assert not check(149)['all_minimum']
    assert drawdown(pd.Series([-.1,.05]))==pytest.approx(-.1)

def panel():
    cols=['SPY','XOM',*v.SECTOR_TO_ETF.values()]
    prices=pd.DataFrame(100*np.exp(np.random.default_rng(1).normal(0,.025,(320,len(cols))).cumsum(axis=0)),index=dates,columns=cols)
    return {'open':prices,'close':prices.copy()}

def test_replay():
    m,l,w,x=evaluate(panel(),[event(i) for i in range(10,290,20)])
    assert m['lots']==14 and w.total_entries.sum()==14
    assert l.net_initial_nav.sum()==pytest.approx((1+x).prod()-1)
    assert (l.fees_initial_nav>0).all()
    assert np.allclose(paired(x,x),0)

def test_float32_reconcile():
    p=panel()
    p['open']=p['open'].astype('float32')
    p['close']=p['close'].astype('float32')
    m,l,w,x=evaluate(p,[event(i) for i in range(10,290,20)])
    assert m['lots']==14
    assert l.net_initial_nav.sum()==pytest.approx((1+x).prod()-1)

def test_missing():
    p=panel()
    p['open'].loc[dates[15],'XOM']=np.nan
    with pytest.raises(ValueError,match='unpriced active lot'):
        evaluate(p,[event(10),event(70)])

def test_isolation(monkeypatch):
    from .run import variants,A,B
    p=panel()
    p['eligible']=pd.DataFrame(True,index=dates,columns=['XOM'])
    u={key:frame.rename(columns={'XOM':'CVX'}) for key,frame in p.items()}
    filings=pd.DataFrame({'ticker':['XOM','CVX']})
    def insider(rows,*args,**kwargs):
        return [event(25,3,'S1',rows.ticker.iloc[0])]
    for key in ['generate_s1_v5','generate_s1_insider_60d']:
        monkeypatch.setattr(v,key,insider)
    for key in ['generate_s4_v5','generate_s4_mom_pullback_events']:
        monkeypatch.setattr(v,key,lambda *a,**kw:[event(40,2,'S4')])
    monkeypatch.setattr(v,'generate_s2_pead_gap_events',lambda *a,**kw:[event(42,.02,'gap')])
    monkeypatch.setattr(v,'generate_s2_earnings_events',lambda *a,**kw:[event(60),event(100)])
    p['close'].loc[dates[60],'XOM']=p['close'].loc[dates[59],'XOM']*1.5
    p['close'].loc[dates[100],'XOM']=p['close'].loc[dates[99],'XOM']*.5
    books=variants(p,filings,filings,filings,u,{})
    assert len(books)==7
    assert books[B][1]==books['anchor'][1]
    assert len(books[A][1])==4 and len(books['D_S1_only_expansion'][1])==5
    assert 'CVX' not in p['open']
    for k in ['E_sector','F_sector_vol']:
        assert [e.signal_date for e in books[k][1] if e.sleeve=='S2']==[dates[60]]
