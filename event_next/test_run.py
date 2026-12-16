import numpy as np
import pandas as pd
from .run import audit, difference, run, books
from src.event_alpha.data_loader import fetch_or_load_event_ohlcv
from src.event_alpha.config import EventAlphaConfig


def test_reconcile():
    a=audit()
    assert (a.weeks>0).all()
    assert a.loc["original","lots"]>=a.loc["S1_S2_inside_original","lots"]


def test_paired():
    x=pd.Series([.1,-.1,.2]*30)
    assert np.allclose(difference(x,x,draws=50),0)


def test_offline_and_future(tmp_path):
    rng=np.random.default_rng(3)
    dates=pd.bdate_range('2019-01-01','2025-05-30')
    data={}
    for t in ('XOM','XLE','SPY'):
        r=rng.normal(.0002,.009,len(dates))
        v=np.full(len(dates),1e6)
        if t=='XOM':
            r[70::34]=.05
            v[70::34]=2e7
        c=100*np.exp(r.cumsum())
        for name,a in dict(open=c*.998,close=c,high=c*1.001,low=c*.97,volume=v).items():
            data[name+'_'+t]=a
    f=tmp_path/'ohlcv_2016_2026.parquet'
    pd.DataFrame(data,index=dates).to_parquet(f)
    purchases=pd.DataFrame([dict(signal_date=d,ticker='XOM',RPTOWNERCIK=i,dollar_value=75000,
        ACCESSION_NUMBER=str(d)+str(i),has_exact_acceptance_ts=True)
        for d in dates[100::120] for i in [1,2]])
    purchases.to_parquet(tmp_path/'sec_form4_purchases_2016_2026.parquet')
    panels,_=fetch_or_load_event_ohlcv(EventAlphaConfig(),cache_path=f)
    before=books(panels,purchases)
    panels['close'].iloc[700:]=1
    after=books(panels,purchases)
    for key in before:
        assert [e for e in before[key] if e.signal_date<dates[700]]==[e for e in after[key] if e.signal_date<dates[700]]
    out=tmp_path/'trial'
    run(out,tmp_path)
    frame=pd.read_csv(out/'comparison.csv')
    assert len(frame)==5 and frame.trades.min()>0
    for row in frame.itertuples():
        weekly=pd.read_csv(out/(row.book+'_weekly.csv'))
        assert weekly.total_entries.sum()==row.trades


def test_drought_and_duplicate_helpers():
    from .analyze import _dup_and_roll_counts, _longest_drought
    assert _longest_drought(pd.Series([1, 0, 0, 0, 2, 0, 1])) == 3
    ldg = pd.DataFrame([
        {"ticker": "XOM", "entry_date": "2024-01-02", "exit_date": "2024-01-09"},
        {"ticker": "XOM", "entry_date": "2024-01-09", "exit_date": "2024-01-16"},
        {"ticker": "XOM", "entry_date": "2024-01-09", "exit_date": "2024-01-16"},
    ])
    dups, rolls = _dup_and_roll_counts(ldg)
    assert dups == 1
    assert rolls == 2
