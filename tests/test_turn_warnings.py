from app.turn_warnings import TurnEpisode, warning_reading
from app.turn_context import TurnContext
from app.store import Store
from app.engine import Engine
from app.market import calendar


def test_top_breakout_and_wick_can_warn_before_a_drop():
    rows=[dict(time=str(i),open=99.9,close=100,low=99.5,high=100.5,volume=100) for i in range(82)]
    rows[-1].update(open=100,high=104,low=99,close=100.2,volume=200)
    top=warning_reading(rows,True)
    assert top['triggered'] and top['reference']==104
    assert not warning_reading(rows,False)['triggered']
    rows[-1]['high']=None
    assert warning_reading(rows,True)['score'] is None


def test_quiet_retest_differs_from_heavy_selling():
    rows=[dict(time=str(i),open=100,close=100,low=99,high=101,volume=100) for i in range(82)]
    rows[-10].update(low=94,volume=200)
    rows[-1].update(open=94.6,low=94.4,high=97,close=96,volume=80)
    assert warning_reading(rows,False)['triggered']
    rows[-1]['volume']=240
    assert not warning_reading(rows,False)['triggered']


def test_watch_lifecycle_fixed_reference_and_first_confirmation():
    tracker=TurnEpisode(True)
    warning=dict(triggered=True,reference=105)
    quiet=dict(triggered=False,reference=104)
    assert tracker.step('d0',101,warning,0,0)
    assert not tracker.step('d1',102,warning,0,1)
    assert not tracker.step('d2',104,quiet,1,2)
    assert tracker.watch['state']=='已获趋势确认' and tracker.watch['resolved']=='d2'
    tracker.step('d3',100,quiet,2,3)
    assert tracker.confirmation['date']=='d2'
    tracker.step('d4',104,warning,0,4)
    tracker.step('d5',106,quiet,1,5)
    assert tracker.watch['state']=='已越过参考价' and tracker.watch['date']=='d4'
    tracker.step('d6',101,warning,0,6)
    for i in range(7,27):
        tracker.step(str(i),100,quiet,0,i)
    assert tracker.watch['state']=='20日到期'


def test_price_pivot_cannot_diverge_before_two_right_bars():
    rows=[dict(time=str(i),open=100,close=100,low=99,high=101,volume=100) for i in range(86)]
    rows[70].update(open=101,close=108,high=109)
    rows[81].update(open=101,close=102,high=110)
    assert not warning_reading(rows[:82],True)['factors'][3]['passed']
    assert not warning_reading(rows[1:83],True)['factors'][3]['passed']
    assert warning_reading(rows[2:84],True)['factors'][3]['passed']


def test_industry_comparison_requires_same_completed_sessions(tmp_path):
    store=Store(tmp_path/'stock.db')
    end='2026-11-25'
    days=[s.date().isoformat() for s in calendar().sessions_window(end,-6)]
    bars=[dict(time=d,close=100+i) for i,d in enumerate(days)]
    store.put_bars('MU','1D',bars)
    context=TurnContext(Engine(store))
    assert context.read('MU',end)['relative_pct_points'] is None
    store.put_bars('SOXX','1D',[dict(time=d,close=100) for d in days])
    assert round(context.read('MU',end)['relative_pct_points'],3)==5


def test_bottom_details_separate_reclaim_and_partial_wick_credit():
    bars=[dict(time=str(i),open=100,close=100,low=99,high=101,volume=100) for i in range(82)]
    bars[-9].update(low=96,volume=200)
    bars[-1].update(open=96.3,low=95,high=97.6,close=97,volume=154.35)
    result=warning_reading(bars,False)
    assert result['pattern']['label']=='盘中跌破前低后收回'
    detail=result['wick_detail']
    assert not detail['missing'] and abs(detail['parts'][0]['points']-9.4)<1e-9
    assert 0<detail['points']<25 and not result['factors'][2]['passed']
    assert result['score']==25*sum(f['passed'] for f in result['factors'])
    tomorrow=dict(time='82',open=97,low=96.5,high=98,close=97.8,volume=120)
    assert warning_reading(bars[1:]+[tomorrow],False)['pattern']['label']=='收回后次日守住并上涨'
    bars[-1]['volume']=80
    assert warning_reading(bars,False)['wick_detail']['points']==0


def test_ten_session_comparison_fills_legacy_peer_cache(tmp_path,monkeypatch):
    from app import turn_context
    end='2026-11-25'
    days=[s.date().isoformat() for s in calendar().sessions_window(end,-11)]
    store=Store(tmp_path/'peer.db')
    store.put_bars('MU','1D',[dict(time=d,close=100+i) for i,d in enumerate(days)])
    store.set('turn_peer_SOXX',dict(day=end,value=0))
    requests=[]
    class Provider:
        def connect(self,port): pass
        def close(self): pass
        def history(self,code,tf,start,end):
            requests.append((code,start,end))
            return [dict(time=d,close=100) for d in days]
    monkeypatch.setattr(turn_context,'MoomooProvider',Provider)
    engine=Engine(store)
    engine.connected=True
    context=TurnContext(engine)
    assert round(context.read('MU',end)['relative_10d_pct_points'],6)==10
    assert round(context.read('MU',end)['relative_10d_pct_points'],6)==10
    assert requests==[('SOXX',days[0],end)]
