"""Replay benchmark zone contacts on synchronized, closed regular-session bars."""
from bisect import bisect_right
from datetime import timedelta
from functools import lru_cache
from threading import Lock
from time import monotonic

from .cross_levels import ranked_zones
from .index_proxy import point_bars
from .market import ET, TIME_LABELS, bar_end, completed, expected_last_close, now_utc, parse_time
from .technicals import geometry
from .timeframes import SOURCES, derive, weekly


class HistoricalLevels:
    def __init__(self, frames):
        self.frames = frames
        self.ends = {tf: [bar_end(b, tf) for b in bars] for tf, bars in frames.items()}
        self.last = {}
        self.key = self.zones = None

    def at(self, cutoff):
        frames, studies = {}, {}
        version = []
        for tf, bars in self.frames.items():
            expected = expected_last_close(tf, cutoff)
            n = bisect_right(self.ends[tf], expected)
            if not n or self.ends[tf][n-1] != expected:
                continue
            version.append((tf, n))
            if self.last.get(tf, (None,))[0] != n:
                window = bars[max(0, n-200):n]
                self.last[tf] = (n, window, geometry(window))
            _, frames[tf], studies[tf] = self.last[tf]
        if version != self.key:
            self.key, self.zones = version, ranked_zones(frames, studies, cutoff)
        return self.zones


def nearest(zones, price, side):
    # Distance to the near edge of the area, zero anywhere inside it.
    candidates = []
    for z in zones:
        if z['side'] != side:
            continue
        if side == '支撑' and z['low'] <= price:
            gap = max(0, price-z['high'])
        elif side == '阻力' and z['high'] >= price:
            gap = max(0, z['low']-price)
        else:
            continue
        candidates.append((gap, z))
    if not candidates:
        return None
    gap, z = min(candidates, key=lambda pair: pair[0])
    return dict(price=z['price'], low=z['low'], high=z['high'], tf=z['tf'],
                distance=gap, percent=100*gap/price)


def replay(index_bars, stock_bars, benchmark, stock):
    stock_by_time = {parse_time(b['time']): b for b in stock_bars}
    events, contexts = [], []
    previous = pending = None
    active = set()
    for b in index_bars:
        start = parse_time(b['time'])
        end = bar_end(b, '5m').astimezone(ET).isoformat()
        # Opening snapshots contain exclusively bars settled by the interval start.
        levels = benchmark.at(start)
        own = stock_by_time.get(start)
        consecutive = previous and bar_end(previous, '5m') == start
        if not consecutive:
            active.clear()
        overlaps = set()
        hits = []
        for z in levels:
            if z['high'] < b['low'] or z['low'] > b['high']:
                continue
            side = z['side']
            key = (side, z['low'], z['high'])
            overlaps.add(key)
            if key in active:
                continue
            # A gap over the entire zone is not a traded touch. At the open
            # the opening print is the only observed approach reference.
            approach = previous['close'] if consecutive else b['open']
            if side == '支撑' and approach < z['low'] or side == '阻力' and approach > z['high']:
                continue
            if own:
                hits.append(z)
        active, previous = overlaps, b
        if own and levels:
            contexts.append(dict(end=end, close=b['close'],
                                 support=nearest(levels,b['close'],'支撑'),
                                 resistance=nearest(levels,b['close'],'阻力')))
        if own and consecutive:
            for event in pending or ():
                side, low, high = event['side'], event['low'], event['high']
                close = b['close']
                state = ('收在支撑上方' if side=='支撑' else '收盘越过压力') if close>high else (
                    '收盘跌破支撑' if side=='支撑' else '收在压力下方') if close<low else '仍在区间内'
                event['follow'] = dict(end=end, status=state, close=close)
        pending = []
        if hits:
            own_levels = stock.at(start)
            for z in hits:
                side = z['side']
                level = nearest(own_levels, own['close'], side)
                if level:
                    level['tested'] = own['low'] <= level['high'] and own['high'] >= level['low']
                evidence = max(len(z['periods']), z['touches'])
                event = dict(end=end, side=side, tf=z['tf'], grade='强' if evidence>=3 else '中' if evidence==2 else '弱',
                             low=z['low'], high=z['high'], price=z['price'], stock_close=own['close'], stock_level=level)
                events.append(event)
                pending.append(event)
    return dict(events=events, contexts=contexts)


class IndexTouches:
    def __init__(self, store, anchors):
        self.store, self.anchors = store, anchors
        self.lock = Lock()
        self.cache = {}

    def read(self, symbol, etf):
        now = now_utc()
        key = symbol, etf
        with self.lock:
            cached = self.cache.get(key)
            if cached and monotonic() < cached[0]:
                return cached[1]
        ref = self.anchors.reference(etf)
        factors = ref['factors']
        @lru_cache(maxsize=None)
        def bars(code, tf):
            return completed(self.store.bars(code, tf), tf, now)
        minute = point_bars(bars(etf,'5m'), factors)
        stock_minute = bars(symbol,'5m')
        result = dict(code=ref['code'], etf=etf, contexts=[], events=[])
        if minute and stock_minute:
            daily = point_bars(bars(etf,'1D'), factors)
            benchmark = HistoricalLevels({'1D':daily, '1W':weekly(daily), '60m':point_bars(bars(etf,'60m'), factors)})
            stock = HistoricalLevels({tf:derive(tf,bars(symbol,SOURCES.get(tf,tf))) for tf in TIME_LABELS})
            result.update(replay(minute, stock_minute, benchmark, stock))
        with self.lock:
            if len(self.cache)>=64:
                self.cache.clear()
            result['expected'] = expected_last_close('5m',now).astimezone(ET).isoformat()
            self.cache[key] = (monotonic()+30, result)
        return result
