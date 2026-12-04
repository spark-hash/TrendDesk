from datetime import date, datetime, timedelta

import pytest

from app.extended_hours import analysis_context, chart_day, session_clock, session_view
from app.market import ET
from app.provider import normalize_bars


def et(value):
    return datetime.fromisoformat(value).replace(tzinfo=ET)


@pytest.mark.parametrize('stamp,day,session', [
    ('2026-11-25 09:29', '2026-11-25', '盘前'),
    ('2026-11-25 09:30', '2026-11-25', '常规盘'),
    ('2026-11-25 20:00', '2026-11-25', '休市'),  # Thanksgiving next day
    ('2026-11-27 13:00', '2026-11-27', '盘后'),
    ('2026-11-27 17:00', '2026-11-27', '休市'),
    ('2026-11-29 20:00', '2026-11-30', '夜盘'),
    ('2026-11-30 00:05', '2026-11-30', '夜盘'),
    ('2026-03-08 20:05', '2026-03-09', '夜盘'),  # DST
])
def test_clock_and_overnight_trade_date(stamp, day, session):
    assert chart_day(et(stamp)).isoformat() == day
    assert session_clock(et(stamp)) == session


def test_moomoo_bar_ends_and_isolated_regular_history():
    times=['2026-11-24 20:05','2026-11-25 04:00','2026-11-25 04:05',
           '2026-11-25 09:30','2026-11-25 09:35','2026-11-25 16:00','2026-11-25 16:05']
    records=[dict(time_key=t,open=100,high=101,low=99,close=100,volume=12) for t in times]
    regular=normalize_bars(records,'5m')
    bars=normalize_bars(records,'5m',all_sessions=True)
    assert len(regular)==2 and regular[0]['time'][11:16]=='09:30'
    day=date(2026,11,25)
    view=session_view('SPY',day,bars+bars,et('2026-11-25 16:04'))
    assert [s['count'] for s in view['sessions']]==[2,2,2,0]
    assert view['bars'][0]['time'].startswith('2026-11-24T20:00')
    assert analysis_context(view,'post')['as_of'] is None
    assert analysis_context(view,'pre')['as_of'].startswith('2026-11-25T09:30')
    assert [b['session'] for b in view['bars']]==['overnight']*2+['pre']*2+['regular']*2
    assert view['sessions'][0]['volume']==24


def test_overnight_indicator_continuity_and_missing_last_postmarket_bar():
    from app.market_studies import extended_momentum
    start=et('2026-12-01 16:00')
    bars=[dict(time=(start+timedelta(minutes=5*i)).isoformat(),open=100+i,high=101+i,
               low=99+i,close=100+i,volume=12) for i in range(52)]
    def packet(records):
        return session_view('MU',date(2026,12,2),records,et('2026-12-01 20:16'))
    view=packet(bars)
    live=extended_momentum(view['bars'],view['momentum_history'])
    assert len(live)==3 and view['sessions'][0]['count']==3
    assert live[0]['time']==bars[48]['time']
    for key in ('rsi6','rsi','dif','dea','hist'):
        assert live[0][key]==extended_momentum(bars[:49])[-1][key]
        assert live[0][key] is not None
    gap=packet(bars[:47]+bars[48:])
    assert extended_momentum(gap['bars'],gap['momentum_history'])[0]['dif'] is None


def test_session_vwap_and_platform_are_scoped_to_closed_five_minute_bars():
    from app.market_studies import extended_momentum,session_indicators
    start=et('2026-11-24 23:05')
    rows=[dict(session='overnight',time=(start+timedelta(minutes=5*i)).isoformat(),open=100,
               close=100,high=102 if i%4==0 else 101,low=98 if i%4==2 else 99,volume=i+1)
          for i in range(21)]
    rows[-1].update(high=106,close=105)
    summary={'id':'overnight','start':start.isoformat()}
    source=[dict(rows[0],session='post',close=999),*rows,dict(rows[-1],close=888,complete=False)]
    items=session_indicators(extended_momentum(source),summary,6,30)
    typical=sum((b['high']+b['low']+b['close'])/3*b['volume'] for b in rows)/sum(b['volume'] for b in rows)
    assert items['vwap']['value']==pytest.approx(typical)
    event=items['platform_latest']
    assert event['stage']=='first' and event['at']==(start+timedelta(minutes=105)).isoformat()
    after_gap=session_indicators(extended_momentum(rows[:4]+rows[5:]),summary,6,30)
    assert after_gap['vwap']['value'] is None and 'platform_latest' not in after_gap


def test_analysis_uses_only_selected_session_and_rejects_stale_chart(tmp_path, monkeypatch):
    import json
    from fastapi.testclient import TestClient
    from app.advisor import Advisor
    from app.extended_hours import ExtendedFeed
    from app.main import create_app
    from app.store import Store
    now=et('2026-11-25 20:10')
    bars=[dict(time=et('2026-11-24 21:00').isoformat(),open=99,close=100,high=101,low=98,volume=50),
          dict(time=et('2026-11-25 10:00').isoformat(),open=104,close=105,high=106,low=100,volume=500)]
    view=session_view('SPY',now.date(),bars,now)
    monkeypatch.setattr(ExtendedFeed,'read',lambda self,code,day:view)
    monkeypatch.setenv('OPENAI_API_KEY','test')
    requests=[]
    def capture(self,payload,scope):
        requests.append(payload)
        return {'model':payload['model']},'夜盘解读',{},'test'
    monkeypatch.setattr(Advisor,'_respond',capture)
    with TestClient(create_app(Store(tmp_path/'sessions.db'),False),headers={'X-TrendDesk':'local'}) as client:
        path='/api/extended-hours/SPY'
        assert len(client.get(path).json()['bars'])==2
        params=dict(session='overnight',day='2026-11-25',as_of='old',rsi_period='6',oversold='20')
        assert client.post(path+'/analysis',params=params).status_code==409
        params['as_of']=view['sessions'][0]['as_of']
        reply=client.post(path+'/analysis',params=params).json()
        assert reply['focus']=='夜盘' and '11-24 21:00 至 11-24 21:05 ET' in reply['text']
        assert '累计 50 股' in reply['text'] and '缺少历史同期对照' in reply['text']
        assert client.post(path+'/analysis',params=dict(params,session='post')).status_code==409
        response=client.post(path+'/analysis',params=dict(params,indicator='rsi')).json()
        assert '夜盘（非常规时段）' in response['text'] and '休市（非盘中）' in response['text']
        focus=json.loads(requests[-1]['input'])
        assert focus['observed_is_regular'] is False and focus['current_is_regular'] is False
        assert list(focus['evidence'])==['rsi'] and focus['evidence']['rsi']['title']=='RSI(6)'
        daytime=dict(params,session='regular',as_of=view['sessions'][2]['as_of'],indicator='all')
        assert client.post(path+'/analysis',params=daytime).status_code==200
        daytime_context=json.loads(requests[-1]['input'])
        assert daytime_context['observed_is_regular'] and not daytime_context['current_is_regular']
        assert {'price','vwap','channel','platform','macd','macd_div','rsi','rsi_div'}<=daytime_context['evidence'].keys()
    assert len(requests)==3
    context=json.loads(requests[0]['input'])['trading_sessions']
    assert [s['id'] for s in context['sessions']]==['overnight']
    assert context['sessions'][0]['volume']==50 and context['timezone']=='America/New_York'
    assert context['rsi']['rsi']['title']=='RSI(6)' and context['rsi']['rsi']['oversold']==20
    assert context['rsi']['rsi']['value'] is None
    assert '夜盘' in requests[0]['instructions']


def test_session_body_must_state_both_clocks_and_avoid_unbenchmarked_claims():
    from app.advisor import session_opening,verified_session_text
    snapshot=dict(symbol='MU',as_of='2026-12-01T16:00:00-05:00',trade_date='2026-12-01',
                  observed_session='常规盘',current_clock='盘前',clock_observed_at='2026-12-02T07:00:00-05:00')
    opening=session_opening(snapshot)
    assert '2026-12-01 16:00' in opening and '2026-12-02 07:00 查询时是盘前（非盘中）' in opening
    good=opening+'\n当时收盘靠近通道下沿。'
    assert verified_session_text(good,opening)==good
    for text in ['当时收盘靠近通道下沿。',opening+'目前还没明显走弱。',opening+'当日参与度不低。',
                 opening+'当时出现放量反弹。',opening+'市场交投活跃。']:
        assert '未通过' in verified_session_text(text,opening)
