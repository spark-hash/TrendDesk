from datetime import datetime, timezone
import json

from fastapi.testclient import TestClient
import httpx
import pytest

from app import main
from app.market import calendar
from app.store import Store
from app.turning import latest_turns, turning_reading
from scripts.replay_turns import outcome, regime

NOW=datetime(2026,11,26,15,tzinfo=timezone.utc)
DAYS=[s.date().isoformat() for s in calendar().sessions_window('2026-11-25',-82)]


def history(prices):
    return [dict(time=d,close=c,volume=100) for d,c in zip(DAYS,prices,strict=True)]


@pytest.mark.parametrize('top,prices',[(True,[90]*62+[110]+[103]*14+[102,101,100,99,98]),
                                      (False,[110]*62+[90]+[96]*14+[97,98,99,100,101])])
def test_direction_and_reference(top,prices):
    bars=history(prices)
    result=turning_reading(bars,top)
    assert result['level']==2 and result['score']>=80 and result['pivot_date']==DAYS[62]
    assert result['factors'][2]['passed'] and result['factors'][4]['passed']
    for b in bars[-5:]: b['volume']=0
    assert turning_reading(bars,top)['score'] is None
    assert latest_turns('AAPL',bars[1:],NOW)['readings']==[]
    assert not turning_reading(history([100]*82),top)['active']


def test_directional_outcomes_and_environment():
    b=[dict(open=1,close=1),dict(open=100,close=110),dict(open=105,close=90)]
    top=outcome(b,0,2,True,109)
    assert top['ret']==pytest.approx(10) and top['dd']==pytest.approx(-10) and top['invalid']
    bottom=outcome(b,0,2,False,90)
    assert bottom['dd']==pytest.approx(100*(90/110-1)) and not bottom['invalid']
    assert outcome(b,1,2,False,90) is None
    assert regime([100]*252)=='普通' and regime(list(range(100,352)))=='牛市'
    assert regime(list(range(500,248,-1)))=='熊市'
    assert regime([100]*231+([75,88]*10)+[75])=='危机'


def test_live_routes_and_ai(tmp_path,monkeypatch):
    store=Store(tmp_path/'turns.db')
    monkeypatch.setattr(main,'now_utc',lambda:NOW)
    monkeypatch.setenv('OPENAI_API_KEY','test-only')
    monkeypatch.setattr(main.Macro,'read',lambda self:dict(checked=NOW.isoformat(),sentiment='',
        indicators=[dict(title='美国失业率',code='UNRATE',date='2026-10-01',value=4.1,stale=False)],
        news=[dict(title='政策公告',cached=False)],unavailable=[]))
    monkeypatch.setattr(main.StudyFeed,'read',lambda self,code,tf,section:dict(
        sections={'fundamental':{'growth':{'status':'+12%'}}},times={'fundamental':'2026-11-25'},errors={}))
    calls=[]
    def respond(url,**kwargs):
        calls.append(json.loads(kwargs['json']['input']))
        return httpx.Response(200,request=httpx.Request('POST',url),json={'status':'completed','model':'test',
            'output':[{'type':'message','content':[{'type':'output_text','text':'解读。'}]}]})
    monkeypatch.setattr(httpx,'post',respond)
    with TestClient(main.create_app(store,run_worker=False),headers={'X-TrendDesk':'local'}) as client:
        assert client.post('/api/turns/MSFT/analysis').status_code==409
        for symbol in ('SPY','AAPL'):
            store.put_bars(symbol,'1D',history([100]*81+[96]))
            query='?market='+str(symbol=='SPY').lower()
            url='/api/turns/'+symbol
            data=client.get(url+query).json()
            assert len(data['readings'])==(1 if symbol=='SPY' else 2)
            assert client.post(url+'/analysis'+query+'&as_of=2020-01-01').status_code==409
            reply=client.post(url+'/analysis'+query)
            assert reply.status_code==200 and '暂时没有明显' in reply.json()['text']
            assert [(r['side'],r['stage'],r['score']) for r in calls[-1]['evidence']['readings']]==[
                (r['side'],r['stage'],r['score']) for r in data['readings']]
            assert all('factors' not in r for r in calls[-1]['evidence']['readings'])
            assert calls[-1]['macro']['indicators'][0]['title']=='美国失业率'
            assert calls[-1]['macro']['headlines'][0]['title']=='政策公告'
            if symbol=='SPY': assert calls[-1]['asset_type']=='大盘ETF' and 'fundamentals' not in calls[-1]
            else: assert calls[-1]['fundamentals']['growth']['status']=='+12%'
        candles=[dict(time=d,open=99.9,close=100,low=99.5,high=100.5,volume=100) for d in DAYS]
        candles[-1].update(open=100,high=104,low=99,close=100.2,volume=200)
        store.put_bars('AAPL','1D',candles)
        early=client.post('/api/turns/AAPL/analysis')
        assert early.status_code==200 and '暂时没有明显' not in early.json()['text']
        top=calls[-1]['evidence']['readings'][0]
        assert top['level']==0 and top['warning']['triggered'] and top['last_warning']['state']=='观察中'
