from datetime import datetime, timezone
from math import sin

import pandas as pd
import pytest

from app.market_history import analogues, backtest, daily_records, lifecycle, match, price_crossings, state_history, stats, warning
from app.market_model import MarketModel, RULES
from app.market_sources import HY, summarize_observations


def inputs(n=420):
    days=pd.bdate_range('2000-01-03',periods=n).strftime('%Y-%m-%d').tolist()
    bars={}
    breadth={}
    for i,d in enumerate(days):
        close=100+sin(i*.1)*.25 if i<n-6 else 100-(i-n+7)*.65
        bars[d]=[close+.55,close+.6,close-.2,close,2300] if i>=n-6 else [close+.12,close+.35,close-.2,close,1000]
        breadth[d]=dict(members=500,priced=500,n20=500,n50=498,n200=495,a20=40,a50=50,a200=60,
                        adv=240,declines=255,pairs=499,nyear=490,highs=5,lows=6)
    return days,bars,breadth


def test_trend_independent_and_contemporaneous_coverage():
    days,bars,breadth=inputs()
    m=MarketModel({'SPY':bars},breadth,{}, {})
    assert m.prices.rally.iat[-1]<.05
    assert m.scores['bear'].score.iat[-1]>=RULES['confirmation']
    assert m.scores['macro'].coverage.iat[-1]==0
    assert m.scores['top'].coverage.iat[-1]<100
    assert m.details(-1,'top')[4]['points'] is None
    assert list(m.dims)==['top','bottom','bear','bull','macro']
    b2={d:v for d,v in breadth.items() if d<days[-2]}
    missing=MarketModel({'SPY':bars},b2,{}, {})
    records=daily_records(missing,[])
    assert not records[-1]['breadth_ok'] and state_history(records)[0]=='证据不足'


@pytest.mark.parametrize('level,rank,d5,d10,peak,expected',[
    (3,.3,0,.02,3.02,15),(6,.85,-.12,-.18,6.35,15),(6,.85,0,0,6,8),
    (3,.2,.12,.12,3,5),(6,.9,.12,.18,6,0)])
def test_credit_vintage_and_units(level,rank,d5,d10,peak,expected):
    days,bars,breadth=inputs(280)
    v=days[-2]
    data={HY:{v:dict(value=level,date=v,rank=rank,d5=d5,d10=d10,peak10=peak)}}
    m=MarketModel({'SPY':bars},breadth,{},data)
    assert m.details(-2,'bottom')[4]['points'] is None
    assert m.details(-1,'bottom')[4]['points']==expected
    assert m.details(-1,'bottom')[4]['raw']['五期bp']==pytest.approx(d5*100)


def test_no_future_pivot_and_frozen_append():
    days,bars,breadth=inputs()
    def model(data): return MarketModel({'SPY':data},breadth,{}, {})
    full=model(bars)
    prefix=model({d:b for d,b in bars.items() if d<=days[-11]})
    assert prefix.details(-1,'bear')==full.details(-11,'bear')
    before=daily_records(prefix,[])
    after=daily_records(full,before)
    assert after[:len(before)]==before
    assert len(after)==len(days)
    assert not warning(after[-1],'bottom',100)
    assert not analogues(after[:100])


def test_episode_keeps_first_warning_and_intraday_risk():
    _,bars,b=inputs()
    records=daily_records(MarketModel({'SPY':bars},b,{},{}),[])[-3:]
    for i,r in enumerate(records):
        r.update(draw=-.1,breadth_ok=True,price=[100,105,95 if i==0 else 85,100 if i<2 else 89],ref=[110,90])
        r['scores']['bottom']=[70 if i==0 else 0,100]
        r['scores']['bull']=[0,100]
        r['parts']['bottom']=[10,12,20,10,10,8]
    episode=next(e for e in lifecycle(records) if e['side']=='bottom')
    assert episode['status']=='失效' and episode['resolved_price']==89
    assert episode['mae']==pytest.approx(-15) and episode['duration']==2 and episode['peak']==70


def test_missing_breadth_stays_unknown_on_reported_date():
    days,bars,breadth=inputs()
    breadth[days[-1]]['n50']=100
    m=MarketModel({'SPY':bars},breadth,{}, {})
    assert m.details(-1,'top')[2]['raw']['MA50占比'] is None
    m=MarketModel({'SPY':bars},{},{}, {})
    assert state_history(daily_records(m,[]))[0]=='证据不足'


def test_market_ai_uses_displayed_snapshot_and_selected_profile(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from app.advisor import Advisor
    from app.main import create_app
    from app.market_trend import TrendFeed
    from app.store import Store
    view=dict(date='2026-11-25',stale=False,changes=[],modules={'bear':{'earned':70}})
    monkeypatch.setattr(TrendFeed,'read',lambda self,refresh=False:view)
    monkeypatch.setattr(Advisor,'status',lambda self:{'configured':True})
    calls=[]
    def capture(self,market,profile,*,scope):
        calls.append((market,profile,scope))
        return {'text':'已解释'}
    monkeypatch.setattr(Advisor,'advise',capture)
    with TestClient(create_app(Store(tmp_path/'state.db'),run_worker=False),headers={'X-TrendDesk':'local'}) as client:
        path='/api/market-trend/analysis'
        assert client.post(path+'?as_of=2026-11-24').status_code==409
        assert client.post(path+'?as_of=2026-11-25&profile=deep').status_code==200
        view['stale']=True
        assert client.post(path+'?as_of=2026-11-25').status_code==409
    assert len(calls)==1
    market,profile,scope=calls[0]
    assert (market['focus'],profile,scope)==('market_trend','deep','macro')
    assert market['evidence']['modules']==view['modules']


def test_reference_is_causal_and_equal_prices_do_not_repeat_crossings():
    prices=[100.]*20+[104.,100.2,98.,97.,110.]
    records=[{'price':[p]*4} for p in prices]
    crosses=price_crossings(records)
    assert [e['i'] for e in crosses['top']]==[22]
    assert [e['i'] for e in crosses['bottom']]==[24]
    for i in range(20,len(records)):
        prefix=price_crossings(records[:i+1])
        assert all(prefix[s]==[e for e in rows if e['i']<=i] for s,rows in crosses.items())


def test_one_to_one_timing_and_period_boundaries():
    records=[{'price':[100]*4} for _ in range(130)]
    def signal(i):
        return dict(i=i,side='bottom',status='到期')
    signals=[signal(i) for i in (10,14,35,70,83,100)]
    targets=[12,35,65,99,112]
    assert [(t,e['i']) for t,e in match(signals,targets)]==[(12,10),(35,35),(65,70),(99,100)]
    result=stats(records,signals,targets,lambda i:i<100)
    assert result['timing']==dict(early=1,same=1,late=1,unmatched=2)
    assert result['n']==5 and result['events']==4
    assert result['valid']==3/5 and result['recall']==3/4
    empty=stats(records,[],[],lambda i:True)
    assert empty['valid'] is None and empty['recall'] is None


def test_yearly_gate_is_unchanged_by_future_prices_and_opportunities():
    days,bars,breadth=inputs(1700)
    records=daily_records(MarketModel({'SPY':bars},breadth,{},{}),[])
    prefix=records[:1450]
    first=backtest(prefix,lifecycle(prefix))
    full=backtest(records,lifecycle(records))
    for early,late in zip(first['folds'],full['folds']):
        assert (early['year'],early['side'],early['gate'])==(late['year'],late['side'],late['gate'])
        assert late['baseline']['events']==late['price_only']['events']==late['events']
        for plan in (late,late['baseline'],late['price_only']):
            assert sum(plan['timing'].values())==plan['n']
