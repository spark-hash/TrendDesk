from app.index_touches import HistoricalLevels, replay
from app.market import parse_time


def candle(time, low, high, close):
    return dict(time='2026-12-04T'+time+':00-05:00', open=close, low=low,
                high=high, close=close, volume=30)


class Levels:
    def __init__(self, side, low, high):
        self.zone = dict(side=side, low=low, high=high, price=low, tf='周线',
                         periods=['周线'], touches=3)

    def at(self, _):
        return [self.zone]


def test_closed_five_minute_contacts_use_synchronous_stock_and_later_outcome():
    bars = [candle('10:20',102,103,102), candle('10:25',100,103,102),
            candle('10:30',99,103,99), candle('10:35',96,99,98)]
    own = [candle(b['time'][11:16],54,56,55) for b in bars]
    index, stock = Levels('支撑',100,101), Levels('支撑',49,50)
    at_touch = replay(bars[:2],own,index,stock)['events']
    events = replay(bars,own,index,stock)['events']
    assert len(at_touch) == len(events) == 1
    event = events[0].copy()
    assert event.pop('follow') == dict(end=bars[3]['time'], status='收盘跌破支撑',close=99)
    assert [event] == at_touch and event['end'] == bars[2]['time']
    z = event['stock_level']
    assert z['distance'] == 5 and z['percent'] == 100*5/55 and not z['tested']
    assert not replay(bars,own[:1],index,stock)['events']


def test_gap_across_resistance_is_not_a_touch_and_missing_bar_is_not_bridged():
    index, stock = Levels('阻力',100,101), Levels('阻力',50,51)
    rows = [candle('10:20',96,98,97), candle('10:25',102,104,103),
            candle('10:35',98,101,99), candle('10:45',104,108,105)]
    own = [candle(b['time'][11:16],48,52,51) for b in rows]
    events = replay(rows,own,index,stock)['events']
    assert len(events) == 1 and events[0]['end'][11:16] == '10:40'
    assert events[0]['stock_level']['tested'] and events[0]['stock_level']['distance']==0
    assert 'follow' not in events[0]


def test_future_extremes_cannot_create_a_historical_level():
    yesterday = candle('09:30',50,60,55) | {'time':'2026-12-03T00:00:00-05:00'}
    today = yesterday | {'time':'2026-12-04T00:00:00-05:00', 'high':1999}
    cutoff = parse_time('2026-12-04T10:00:00-05:00')
    past = HistoricalLevels({'1D':[yesterday]}).at(cutoff)
    assert past and HistoricalLevels({'1D':[yesterday,today]}).at(cutoff)==past
