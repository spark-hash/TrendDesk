from datetime import timedelta
from fastapi.testclient import TestClient

from app.index_proxy import IndexAnchors, comparison_structure, comparison_vwap, match_close, point_bars
from app.market import calendar, parse_time
from app.main import create_app
from app.store import Store


def test_index_vwap_weights_points_once_resets_by_session_and_stops_at_gaps():
    start = parse_time('2026-12-03T09:30:00-05:00')
    def bar(i, price, volume):
        return dict(time=(start+timedelta(minutes=i)).isoformat(),high=price+4,low=price-1,
                    close=price,volume=volume)
    minute = [bar(i,100+i,i+1) for i in range(5)]
    five = [bar(0,90,400),bar(5,110,5),bar(15,999,1)]
    pre = bar(-330,200,2) | {'session':'pre'}
    data = dict(bars=minute,five=five,extended=[pre],sessions=[dict(id='pre',start=pre['time'],end=start.isoformat())])
    comparison_vwap(data)
    first = sum((101+i)*(i+1) for i in range(5))
    assert pre['vwap']==201 and minute[0]['vwap']==101
    assert minute[-1]['vwap']==five[0]['vwap']==first/15
    assert five[1]['vwap']==(first+111*5)/20
    assert 'vwap' not in five[2]


def test_comparison_uses_confirmed_index_candles_and_opening_range():
    from app.technicals import geometry
    start = parse_time('2026-12-03T09:30:00-05:00')
    def rows(step):
        return [dict(time=(start+timedelta(minutes=step*i)).isoformat(),open=1000,close=1000,
                     high=1010 if i%5==0 else 1004,low=990 if i%5==2 else 996,volume=120)
                for i in range(36)]
    data = dict(bars=rows(1),five=[],extended=[],sessions=[])
    assert not comparison_structure(data,'minute',start+timedelta(minutes=15))['opening']
    overlay = comparison_structure(data,'minute',start+timedelta(minutes=20,seconds=3))
    assert [(b['low'],b['high']) for b in overlay['opening']]==[(990,1010)]
    assert [b['formed'] for b in overlay['boxes']]==[data['bars'][19]['time']]
    data['bars'] = rows(5)
    data['bars'][25]['complete'] = False
    overlay = comparison_structure(data,'5m',start+timedelta(minutes=130,seconds=3))
    assert overlay['lines'] and overlay['lines']==geometry(data['bars'][:25])[1]


def test_comparison_points_use_prior_anchor_and_leave_minute_gaps(tmp_path, monkeypatch):
    from app.market_studies import StudyFeed
    store = Store(tmp_path/'compare.db')
    def bar(time):
        return dict(time='2026-12-03T'+time+':00-05:00', open=10, high=11, low=9, close=10, volume=100)
    store.put_bars('QQQ','5m',[bar('10:00')])
    monkeypatch.setattr('app.main.now_utc',lambda:parse_time('2026-12-03T12:00:00-05:00'))
    monkeypatch.setattr(IndexAnchors,'reference',lambda self,etf:dict(code='.NDX',factors=[
        (parse_time('2026-12-02T16:00:00-05:00').timestamp(),10),
        (parse_time('2026-12-03T16:00:00-05:00').timestamp(),20)]))
    monkeypatch.setattr(StudyFeed,'external',lambda *args:dict(minute=[bar('10:04')],errors={}))
    with TestClient(create_app(store,run_worker=False)) as client:
        data=client.get('/api/index-comparison/QQQ?tf=minute').json()
        assert data['code']=='.NDX' and [(b['time'],b['close']) for b in data['bars']]==[(bar('10:04')['time'],100)]
        assert data['five']==[bar('10:00')|dict(open=100,high=110,low=90,close=100)]
        assert client.get('/api/index-comparison/QQQ?tf=5m').json()['bars'][0]['close']==100
        assert client.get('/api/index-comparison/MU?tf=5m').status_code==422


def test_index_watch_entry_is_independent_and_uses_one_etf_feed(tmp_path):
    store = Store(tmp_path / 'watch.db')
    with TestClient(create_app(store, run_worker=False)) as client:
        def add(code):
            return client.post('/api/watchlist', headers={'X-TrendDesk': 'local'},
                               json={'symbol': code}).json()

        for etf, alias, canonical in [('VOO', '.spy', '.SPX'), ('QQQ', '.ndx', '.NDX'),
                                      ('ONEQ', '.ixic', '.IXIC'), ('VOO', 'US..SPX', '.SPX')]:
            assert add(etf) == {'symbol': etf}
            before = store.watchlist()
            assert add(alias) == {'symbol': canonical, 'proxy_etf': etf}
            assert store.watchlist() == list(dict.fromkeys([*before, canonical]))
            assert client.app.state.engine.symbols().count(etf) == 1
            assert canonical not in client.app.state.engine.symbols()
        headers = {'X-TrendDesk': 'local'}
        assert client.put('/api/watchlist/order', headers=headers,
                          json=dict(symbol='.spy',anchor='VOO',after=False)).is_success
        assert store.watchlist().index('.SPX')+1 == store.watchlist().index('VOO')
        assert client.delete('/api/watchlist/.SPY', headers=headers).is_success
        assert 'VOO' in store.watchlist() and '.SPX' not in store.watchlist()
        assert client.delete('/api/watchlist/ONEQ', headers=headers).is_success
        assert '.IXIC' in store.watchlist() and 'ONEQ' in client.app.state.engine.symbols()
        assert add('SPY') == {'symbol': 'SPY'}
        assert client.get('/api/index-anchor/SPY').status_code == 404


def test_pair_uses_latest_common_valid_completed_date():
    rows = [dict(observation_date='2026-12-0' + str(i), SP500=v)
            for i, v in enumerate(['7000', '7401.26', '', '7500'], 1)]
    bars = [dict(time=r['observation_date'] + 'T00:00:00-05:00', close=679.17) for r in rows]
    def pair():
        return match_close(rows, bars, 'SP500', '2026-12-02', '2026-12-03')

    anchor = pair()
    assert (anchor['date'], anchor['index_close'], anchor['etf_close']) == ('2026-12-02', 7401.26, 679.17)
    assert anchor['close_time'] == '2026-12-02T21:00:00+00:00'
    bars[1]['close'] = float('nan')
    assert pair() is None


def test_candles_use_only_preceding_anchor_and_preserve_etf_volume():
    factors = [(parse_time(f'2026-12-0{i}T16:00:00').timestamp(), k) for i,k in [(1,10),(2,12)]]
    def bar(t):
        return dict(time=t, open=10, high=11, low=9, close=10, volume=50)
    bars = [bar(t) for t in ['2026-12-01T10:00:00','2026-12-02T09:30:00',
                             '2026-12-02T16:00:00','2026-12-11T09:30:00']]
    converted = point_bars(bars, factors)
    assert [b['close'] for b in converted] == [100,120]
    assert (converted[0]['high'],converted[0]['low'],converted[0]['volume']) == (110,90,50)


def test_reference_uses_only_published_closes_through_last_completed_session(tmp_path, monkeypatch):
    reader = IndexAnchors(Store(tmp_path / 'index.db'))
    days = calendar().sessions_in_range('2026-10-29', '2026-12-04')
    reader.rows = [dict(observation_date=str(day.date()), NASDAQ100=str(i+100))
                   for i,day in enumerate(days)]
    monkeypatch.setattr(reader, '_refresh_closes', lambda end: None)
    monkeypatch.setattr('app.index_proxy.now_utc', lambda: parse_time('2026-12-04T11:40:00-05:00'))
    result = reader.reference('QQQ')
    _, close, low5, high5, low20, high20 = result['rows'][-1]
    assert close == 100 + len(days) - 2
    assert (low5, high5, low20, high20) == (close-4, close, close-19, close)
    assert result['factors'] == [] and result['code'] == '.NDX'


def test_structural_levels_match_stock_algorithm_at_historical_cutoff(tmp_path, monkeypatch):
    from datetime import timedelta
    from math import sin
    from app.cross_levels import ranked_zones
    from app.market import ET, bounds, completed
    from app.technicals import geometry
    from app.timeframes import weekly

    store = Store(tmp_path/'index.db')
    reader = IndexAnchors(store)
    cutoff = parse_time('2026-11-25T11:35:00-05:00')
    daily, hours, factors = [], [], []
    def candle(stamp, price):
        return dict(time=stamp.isoformat(), open=price, low=price-1, high=price+1, close=price, volume=200)
    for i,day in enumerate(calendar().sessions_in_range('2026-05-01','2026-11-27')):
        start,end = bounds(day.date().isoformat())
        price = 100 + sin(i*.29)*6
        daily.append(candle(start.astimezone(ET).replace(hour=0,minute=0),price))
        factors.append((int(end.timestamp()),10+i/100))
        stamp = start
        while stamp < end:
            hours.append(candle(stamp.astimezone(ET),price+sin(len(hours))))
            stamp += timedelta(hours=1)
    for tf,rows in [('1D',daily),('60m',hours)]:
        store.put_bars('QQQ',tf,rows)
    monkeypatch.setattr(reader,'reference',lambda etf:dict(factors=factors,code='.NDX'))
    result = reader.cross_levels('QQQ',cutoff)
    day_points = point_bars(completed(daily,'1D',cutoff),factors)
    frames = {'1D':day_points,'1W':weekly(day_points),'60m':point_bars(completed(hours,'60m',cutoff),factors)}
    assert result['zones'] == ranked_zones(frames,{tf:geometry(rows) for tf,rows in frames.items()},cutoff)
    assert min(result['coverage'].values()) >= 21 and len(result['zones']) > 2
    assert all(parse_time(z['known_from']) <= result['as_of'] <= cutoff for z in result['zones'])
    assert result['as_of'] == parse_time('2026-11-25T11:30:00-05:00')
    # Removing every later bar must leave this replay snapshot identical, including Thanksgiving week.
    for tf,rows in [('1D',daily),('60m',hours)]:
        store.put_bars('QQQ',tf,completed(rows,tf,cutoff),replace=True)
    assert reader.cross_levels('QQQ',cutoff) == result
