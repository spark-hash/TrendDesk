from datetime import datetime, timezone

import httpx
from fastapi.testclient import TestClient

from app import main
from app.macro import Macro, indicator
from app.market import calendar
from app.market_bottom import bottom_reading
from app.store import Store


NOW = datetime(2026, 11, 26, 15, tzinfo=timezone.utc)
DAYS = [s.date().isoformat() for s in calendar().sessions_window('2026-11-25',-82)]


def bars(closes):
    return [dict(time=d,close=v) for d,v in zip(DAYS,closes,strict=True)]


def risks():
    return [dict(code='VIXCLS',peak10=32,value=25,date=DAYS[-2],stale=False),
            dict(code='BAMLH0A0HYM2',peak10=4.2,value=4.0,date=DAYS[-1],stale=False)]


def test_drawdown_must_precede_recovery_and_use_completed_prices():
    rising=bars(list(range(100,182)))
    assert not bottom_reading(rising,risks(),NOW)['setup']['active']
    selloff=bars([100]*81+[90])
    reading=bottom_reading(selloff,risks(),NOW)
    assert reading['stage']=='仍在测试低点' and reading['score']==40
    recovery=bars([100]*65+[90]+[92]*15+[97])
    reading=bottom_reading(recovery+[dict(time='2026-11-27',close=50)],risks(),NOW)
    assert reading['stage']=='反转证据较强' and reading['score']==100
    assert '回落 21.88%' in reading['factors'][3]['value']
    assert '收窄 0.20 个百分点' in reading['factors'][4]['value']
    assert reading['setup']['drawdown']==10 and reading['setup']['low_date']==DAYS[65]
    assert bottom_reading(recovery[1:],risks(),NOW)['setup'] is None
    # A new high after the low cannot manufacture a preceding drawdown.
    assert not bottom_reading(bars([100]*81+[120]),risks(),NOW)['setup']['active']


def test_stale_or_missing_observations_never_award_points():
    metrics=risks()
    metrics[0]['date']=DAYS[-4]
    metrics[1]['stale']=True
    reading=bottom_reading(bars([100]*65+[90]+[92]*15+[97]),metrics,NOW)
    assert reading['score'] is None and reading['score_range']==[60,100]
    assert reading['stage']=='等待跨市场数据'
    assert [row['points'] for row in reading['factors'][-2:]]==[None,None]
    content='observation_date,VIXCLS\n'+'\n'.join(f'{d},{v}' for d,v in zip(DAYS[-11:],[99,32]+[25]*9))
    assert indicator('VIXCLS',content,NOW.date())['peak10']==32


def test_macro_bottom_view_and_ai_use_same_factors(tmp_path,monkeypatch):
    store=Store(tmp_path/'bottom.db')
    env=dict(checked=NOW.isoformat(),indicators=risks(),news=[],unavailable=[],sentiment='')
    monkeypatch.setattr(Macro,'read',lambda self,refresh=False:env)
    monkeypatch.setattr(main,'now_utc',lambda:NOW)
    monkeypatch.setenv('OPENAI_API_KEY','test-only')
    requests=[]
    def respond(url,**kwargs):
        requests.append(kwargs['json'])
        return httpx.Response(200,request=httpx.Request('POST',url),json={'status':'completed','model':'test',
            'output':[{'type':'message','content':[{'type':'output_text','text':'价格已收复近期阻力。'}]}]})
    monkeypatch.setattr(httpx,'post',respond)
    with TestClient(main.create_app(store,run_worker=False),headers={'X-TrendDesk':'local'}) as client:
        endpoint='/api/macro/analysis?focus=bottom&profile=deep'
        assert client.post(endpoint).status_code==409 and not requests
        store.put_bars('SPY','1D',bars([100]*65+[90]+[92]*15+[97]))
        visible=client.get('/api/macro').json()['bottom']
        assert client.post('/api/macro/refresh').json()['bottom']==visible
        assert client.post(endpoint).json()['profile']=='deep'
        import json
        assert json.loads(requests[0]['input'])['bottom']==visible
        assert '概率' in requests[0]['instructions']
