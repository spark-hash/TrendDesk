from datetime import datetime, timezone
from types import SimpleNamespace
from io import BytesIO
from zipfile import ZipFile

import httpx

from app import ai_context as bg
from app.store import Store


def test_history_uses_known_vintage_and_skips_current_news_and_valuation(tmp_path,monkeypatch):
    store=Store(tmp_path/'hist.db')
    cutoff=datetime(2026,11,25,20,0,tzinfo=timezone.utc)
    def get(url,params,**kwargs):
        assert params['coed']=='2026-11-24'
        assert set(params['vintage_date'].split(','))=={'2026-11-24'}
        body=('observation_date,VIXCLS_20261124,DGS10_20261125\n'
              '2026-11-20,24,4\n2026-11-23,23,4.1\n2026-11-25,99,9')
        stream=BytesIO()
        with ZipFile(stream,'w') as z:
            z.writestr('daily,_close.csv',body)
            z.writestr('monthly.csv','observation_date,UNRATE_20261124\n2026-09-01,4.0\n2026-10-01,4.1')
        return httpx.Response(200,request=httpx.Request('GET',url),content=stream.getvalue())
    def filings(store,code,now,*,as_of):
        assert str(as_of)=='2026-11-24' and code=='AAPL'
        return {'growth':{'status':'5%'}},None
    monkeypatch.setattr(httpx,'get',get)
    monkeypatch.setattr(bg,'financials',filings)
    data=bg.AnalysisBackground(store,None,None).stock('AAPL',cutoff=cutoff)
    assert {m['code']:m['value'] for m in data['macro']['indicators']}=={'VIXCLS':23,'UNRATE':4.1}
    assert data['fundamentals']['growth']
    assert 'headlines' not in data['macro'] and 'pe_ttm_ratio' not in data['fundamentals']


def test_current_background_retains_release_dates_and_public_benchmarks(tmp_path,monkeypatch):
    store=Store(tmp_path/'live.db')
    now=datetime(2026,11,26,14,tzinfo=timezone.utc)
    monkeypatch.setattr(bg,'now_utc',lambda:now)
    sessions=bg.calendar().sessions_window('2026-11-25',-6)
    store.put_bars('SPY','1D',[{'time':str(d.date()),'close':100+i} for i,d in enumerate(sessions)])
    store.put_bars('SPY','1D',[{'time':'2026-11-27','close':200}])
    env=dict(checked=now.isoformat(),sentiment='',unavailable=[],news=[],indicators=[
        dict(title='利率',stale=False,date='2026-11-24',value=4.2),
        dict(title='失业率',stale=True,date='2020-01-01',value=10)])
    b=bg.AnalysisBackground(store,SimpleNamespace(read=lambda:env),None)
    out=b.stock('AAPL',study=dict(sections={'fundamental':{'growth':{'status':'10%'}}},
                                  times={'fundamental':'2026-11-25'},errors={}))
    assert out['fundamentals']['growth'] and out['macro']['unavailable']==['失业率']
    assert out['macro']['benchmark_returns']['SPY']['change_5d_pct']==5
    assert out['macro']['indicators'][0]['date']=='2026-11-24'
