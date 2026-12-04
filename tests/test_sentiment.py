from datetime import date, datetime, timedelta, timezone

import httpx
from app import sentiment
from app.store import Store


NOW=datetime(2026,12,4,18,tzinfo=timezone.utc)


def test_intraday_batch_cadence_partial_failure_and_session_close(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    t=[NOW]
    calls=[]
    monkeypatch.setattr(sentiment,'now_utc',lambda:t[0])
    def quote(url,params,**kw):
        assert params['symbols']=='.VIX|.VXN|.VXSMH'
        calls.append(t[0])
        rows=[]
        for code in sentiment.VOL:
            stamp=t[0]-(timedelta(minutes=15) if code=='VXN' else timedelta(seconds=3))
            if code=='VXSMH' and len(calls)>1:
                stamp-=timedelta(days=1)
            rows.append(dict(code=0,symbol='.'+code,last='21.50',last_time=stamp.isoformat(),realTime='true'))
        return httpx.Response(200,json={'FormattedQuoteResult':{'FormattedQuote':rows}},request=httpx.Request('GET',url))
    monkeypatch.setattr(httpx,'get',quote)
    feed=sentiment.Sentiment(None)
    with ThreadPoolExecutor(2) as pool:
        batches=list(pool.map(lambda _:feed.intraday(),range(2)))
    assert batches[0]==batches[1] and len(calls)==1
    first=batches[0]
    assert first['items']['VXN']['delayed'] and not first['items']['VXN']['stale']
    assert first['previous_close_date']=='2026-12-03'
    t[0]+=timedelta(seconds=14)
    assert feed.intraday()==first and len(calls)==1
    t[0]+=timedelta(seconds=1)
    second=feed.intraday()
    assert len(calls)==2 and second['items']['VXSMH']['stale']
    assert second['items']['VXSMH']['at']==first['items']['VXSMH']['at']
    assert feed.quote_snapshot(first['batch_id'])==first
    t[0]=NOW.replace(hour=21)
    assert not feed.intraday()['open'] and len(calls)==2 and not feed.quote_snapshot(first['batch_id'])


def test_daily_countdown_and_minute_checks_are_independent(tmp_path,monkeypatch):
    feed=sentiment.Sentiment(Store(tmp_path/'cadence.db'))
    calls=[]
    target=NOW+timedelta(hours=6)
    def fetch(code,now,cnn_start=None):
        calls.append((code,cnn_start))
        data={'points':{'2026-12-01':30,'2026-12-03':20}}
        if code=='BTC':
            data['next_update']=target.isoformat()
        return data
    monkeypatch.setattr(sentiment,'fetch_series',fetch)
    for t in (NOW,NOW+timedelta(seconds=59),NOW+timedelta(minutes=1)):
        for c in ('BTC','CNN','VIX'):
            feed.series(c,t)
    assert calls==[('BTC',None),('CNN',None),('VIX',None),('CNN','2026-11-26')]
    feed.series('BTC',target)
    assert calls[-1]==('BTC',None)


def test_comparison_uses_same_dates_and_never_ranks_current_against_itself():
    days=sorted(d for d in sentiment.equity_sessions() if d<'2026-12-04')[-255:]
    points={d:40 for d in days}
    records={c:{'data':{'points':dict(points)}} for c in sentiment.VOL}
    records['VIX']['data']['points'][days[-1]]=100
    del records['VXSMH']['data']['points'][days[-1]]
    result=sentiment.compare(records)
    assert result['date']==days[-2] and result['n']==252 and set(result['ranks'].values())=={50}
    assert sentiment.window_stats(list(points.items())[:-1],days[-1],100,252)['1y']['rank']==100
    assert sentiment.window_stats(list(points.items()),days[-1],40,252)['3y']['rank'] is None


def test_crypto_has_seven_day_weeks_365_prior_days():
    day=date(2026,12,4)
    points={(day-timedelta(days=i)).isoformat():min(i,100) for i in range(366)}
    record={'checked':NOW.isoformat(),'data':{'points':points,'source':'Alternative.me','url':'test'}}
    item=sentiment.reading('BTC',record,NOW)
    assert item['week']==-7 and item['ranks']['1y']['n']==365 and item['ranks']['1y']['rank']==0
    assert item['extreme_days']==1 and not item['provisional']


def test_cnn_intraday_and_calendar_boundaries(monkeypatch):
    def point(stamp,value):
        return {'x':datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc).timestamp()*1000,'y':value}
    raw={'fear_and_greed':{'score':36,'rating':'fear','timestamp':'2026-12-04T17:30:00Z'},
         'fear_and_greed_historical':{'data':[point('2026-11-26',80),point('2026-12-02',31),
             point('2026-12-03',33),point('2026-12-04',34),point('2026-12-04T17:30',36)]}}
    monkeypatch.setattr(httpx.Client,'get',lambda self,url,**kw:httpx.Response(200,json=raw,request=httpx.Request('GET',url)))
    for hour in (18,23):
        data=sentiment.fetch_series('CNN',NOW.replace(hour=hour))
        assert data['points']=={'2026-12-02':31,'2026-12-03':33}
        item=sentiment.reading('CNN',dict(data=data,checked=NOW.isoformat()),NOW)
        assert item['value']==36 and item['change']==3 and item['closed']['value']==33 and item['provisional']
    raw['fear_and_greed']['timestamp']='2026-12-04T21:10:00Z'
    assert sentiment.fetch_series('CNN',NOW.replace(hour=23))['points']['2026-12-04']==36


def test_unavailable_sources_and_last_good_survive_restart(tmp_path,monkeypatch):
    store=Store(tmp_path/'sentiment.db')
    feed=sentiment.Sentiment(store)
    good=dict(points={'2026-12-02':18,'2026-12-03':20},source='Cboe',url='test')
    monkeypatch.setattr(sentiment,'fetch_series',lambda code,now:good)
    feed.series('VIX',NOW)
    def fail(code,now):
        raise httpx.ConnectError('offline')
    monkeypatch.setattr(sentiment,'fetch_series',fail)
    monkeypatch.setattr(sentiment,'now_utc',lambda:NOW+timedelta(minutes=20))
    data=sentiment.Sentiment(store).read()
    assert len(data['items'])==5 and data['comparison'] is None
    first,*others=data['items']
    assert first['value']==20 and first['error'] and first['date']=='2026-12-03'
    assert all(m['error'] and 'value' not in m for m in others)


def test_sentiment_ai_uses_displayed_snapshot_and_selected_window(tmp_path,monkeypatch):
    import json
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.advisor import Advisor

    store=Store(tmp_path/'review.db')
    checked=NOW.isoformat()
    days=sorted(d for d in sentiment.equity_sessions() if d<'2026-12-04')[-255:]
    records={code:{'checked':checked,'data':dict(points={d:30 for d in days},source='test',url='test')}
             for code in sentiment.TITLES}
    records['VXSMH']['data']['points'][days[-1]]=50
    records['CNN']['data']['latest']=dict(date='2026-12-04',updated='2026-12-04T13:00:00-05:00',value=25)
    rows=[sentiment.reading(c,r,NOW) for c,r in records.items()]
    view=dict(items=rows,comparison=sentiment.compare(records),snapshot_id='test-view')
    monkeypatch.setattr(sentiment.Sentiment,'read',lambda self:view)
    monkeypatch.setenv('OPENAI_API_KEY','test-only')
    calls=[]
    def respond(self,payload,scope):
        calls.append((scope,payload))
        return {},'测试解读',{},None
    monkeypatch.setattr(Advisor,'_respond',respond)
    with TestClient(create_app(store,run_worker=False)) as client:
        url='/api/macro/sentiment/analysis'
        headers={'X-TrendDesk':'local'}
        assert client.post(url,params={'snapshot_id':'older'},headers=headers).status_code==409
        assert client.post(url,params={'snapshot_id':'test-view','window':'3y','profile':'deep'},headers=headers).json()['profile']=='deep'
        assert len(calls)==1
        scope,payload=calls[0]
        evidence=json.loads(payload['input'])
        assert scope=='macro' and evidence['window']=='近三年'
        assert len(evidence['indicators'])==5
        smh,cnn,btc=evidence['indicators'][2:]
        assert smh['percentile']['rank'] is None and smh['week']==20
        assert cnn['kind']=='盘中暂值' and cnn['previous_close']['date']==days[-1] and cnn['previous_close']['value']==30
        assert btc['kind']=='UTC 自然日日值'
        compare=evidence['comparison_one_year_close']
        assert compare['相对压力居首']==['VXSMH'] and compare['week_changes']['VXSMH']==20
        rows[0]['error']='来源暂未刷新'
        assert sentiment.analysis_context(view,'all')['comparison_one_year_close']['historical_only']
        for row in rows:
            row['stale']=True
        assert client.post(url,params={'snapshot_id':'test-view'},headers=headers).status_code==409
        assert len(calls)==1
