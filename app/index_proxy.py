"""Pair published index closes with unadjusted ETF closes from the same US session."""
import csv
from bisect import bisect_right
from datetime import datetime, timedelta
from io import StringIO
from itertools import groupby
from math import isfinite
from threading import Lock
from time import monotonic

import httpx

from .cross_levels import ranked_zones
from .intraday_structure import replay
from .market import ET, TIME_LABELS, bar_end, bounds, calendar, completed, expected_last_close, now_utc, parse_time
from .provider import MoomooProvider
from .technicals import geometry
from .timeframes import combine, developing_candle, weekly


INDEXES = {
    'VOO': ('标普 500', '.SPX', 'SP500'),
    'QQQ': ('纳斯达克 100', '.NDX', 'NASDAQ100'),
    'ONEQ': ('纳斯达克综合', '.IXIC', 'NASDAQCOM'),
}
ALIASES = {code: etf for etf, (_, code, _) in INDEXES.items()} | {'.SPY': 'VOO'}


def watch_code(value):
    code = value.strip().upper().removeprefix('US.')
    return INDEXES[ALIASES[code]][1] if code in ALIASES else None


def chart_factors(rows, daily, series, now):
    """Daily ETF bars and plotted candles share OpenD's forward-adjusted basis."""
    closes = {r['observation_date']: r.get(series) for r in rows}
    factors = []
    for bar in completed(daily, '1D', now):
        day = bar['time'][:10]
        try:
            ratio = float(closes.get(day)) / bar['close']
        except (ValueError, TypeError, ZeroDivisionError):
            continue
        if isfinite(ratio) and ratio > 0:
            factors.append((int(bounds(day)[1].timestamp()), ratio))
    return factors


def point_bars(bars, factors):
    times = [stamp for stamp, _ in factors]
    result = []
    for bar in bars:
        start = parse_time(bar['time']).timestamp()
        i = bisect_right(times, start) - 1
        if i >= 0 and start - times[i] <= 7 * 86400:
            result.append(bar | {k: bar[k] * factors[i][1] for k in ('open', 'high', 'low', 'close')})
    return result


def comparison_vwap(data):
    """Accumulate index-point typical prices using the proxy ETF's traded volume."""
    sessions = {}
    extended = [s for s in data['sessions'] if s['id'] != 'regular']
    for rows, minutes in ((data['bars'], 1), (data['five'], 5), (data['extended'], 5)):
        for bar in rows:
            bar.pop('vwap', None)
            if not bar.get('complete', True):
                continue
            start = parse_time(bar['time'])
            end = start + timedelta(minutes=minutes)
            kind = bar.get('session', 'regular')
            if kind == 'regular':
                window = bounds(start.astimezone(ET).date().isoformat())
                if not window or not window[0] <= start < end <= window[1]:
                    continue
                opening = window[0]
            else:
                opening = next((parse_time(s['start']) for s in extended if s['id'] == kind
                                and parse_time(s['start']) <= start < end <= parse_time(s['end'])), None)
                if opening is None:
                    continue
            sessions.setdefault((kind, opening), {}).setdefault(end, []).append((minutes, start, bar))
    for (_, opening), ends in sessions.items():
        cumulative = {opening: (0, 0)}
        for end, candidates in sorted(ends.items()):
            # Finish each interval once. Prefer minute observations over an overlapping five-minute bar.
            for _, start, bar in sorted(candidates, key=lambda candidate: candidate[0]):
                volume = bar.get('volume')
                if start not in cumulative or volume is None or not isfinite(volume) or volume < 0:
                    continue
                shares, turnover = cumulative[start]
                shares += volume
                turnover += volume * (bar['high'] + bar['low'] + bar['close']) / 3
                cumulative[end] = shares, turnover
                if shares:
                    for _, _, row in candidates:
                        row['vwap'] = turnover / shares
                break


def period_points(daily, tf, now):
    closed = completed(daily, '1D', now)
    if tf == '1W':
        result = weekly(closed)
    else:
        result = []
        for month, group in groupby(closed, lambda b: b['time'][:7]):
            rows = list(group)
            first = parse_time(rows[0]['time']).date().replace(day=1)
            end = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
            sessions = calendar().sessions_in_range(first, end)
            if [r['time'][:10] for r in rows] == [s.date().isoformat() for s in sessions]:
                result.append(combine(rows, rows[-1]['time']))
    result = [r | {'complete': True} for r in result]
    current = developing_candle(tf, daily, now)
    if current and (not result or result[-1]['time'] < current['time']):
        result.append(current)
    return result


def match_close(rows, bars, series, start, end):
    prices = {b['time'][:10]: b['close'] for b in bars}
    for row in sorted(rows, key=lambda r: r['observation_date'], reverse=True):
        day = row['observation_date']
        if not start <= day <= end or day not in prices:
            continue
        try:
            index = float(row[series])
            price = float(prices[day])
        except (KeyError, ValueError, TypeError):
            continue
        if all(isfinite(v) and v > 0 for v in (index, price)) and (session := bounds(day)):
            return dict(date=day, close_time=session[1].isoformat(), index_close=index, etf_close=price)
    return None


def comparison_structure(data, tf, cutoff):
    """Draw the same confirmed structures as the stock chart, in index points."""
    if tf != 'minute':
        bars = completed([b for b in data['bars'] if b.get('complete',True)],tf,cutoff)
        return dict(lines=geometry(bars)[1], boxes=[], opening=[])
    day = cutoff.astimezone(ET).date().isoformat()
    groups = {}
    for b in data['bars']:
        groups.setdefault((b['time'][:10],'regular',1),{})[b['time']] = b
    days = {day, *(key[0] for key in groups)}
    days.update(s['start'][:10] for s in data['sessions'] if s['id']=='regular')
    for b in data['five']+data['extended']:
        session = b.get('session','regular')
        # Session start identifies the whole overnight session across midnight.
        stamp = parse_time(b['time'])
        session_day = ((stamp + timedelta(hours=4)).date().isoformat() if session=='overnight' else b['time'][:10])
        if session=='regular' and (session_day,session,1) in groups:
            continue
        if session_day in days or session!='regular':
            groups.setdefault((session_day,session,5),{})[b['time']] = b
    lines, boxes, opening = [], [], []
    for (date_key,session,step), by_time in groups.items():
        rows = [b for _,b in sorted(by_time.items()) if b.get('complete',True)
                and parse_time(b['time'])+timedelta(minutes=step,seconds=3)<=cutoff]
        if not rows: continue
        overlay = replay(rows,step)
        lines.extend(overlay['lines'])
        boxes.extend(overlay['boxes'])
        if session=='regular':
            start = bounds(date_key)[0]
            n = 15//step
            if len(rows)>=n and all(parse_time(b['time'])==start+timedelta(minutes=i*step) for i,b in enumerate(rows[:n])):
                opening.append(dict(start=(start+timedelta(minutes=15)).isoformat(),end=rows[-1]['time'],
                                    low=min(b['low'] for b in rows[:n]),high=max(b['high'] for b in rows[:n])))
    return dict(lines=lines,boxes=boxes,opening=opening)


class IndexAnchors:
    def __init__(self, store):
        self.store = store
        self.lock = Lock()
        self.rows = []
        self.series_until = 0
        self.results = {}
        self.references = {}
        self.zone_cache = {}

    def _refresh_closes(self, end):
        if monotonic() < self.series_until:
            return
        response = httpx.get('https://fred.stlouisfed.org/graph/fredgraph.csv',
            params={'id': ','.join(spec[2] for spec in INDEXES.values()),
                    'cosd': (parse_time(end).date()-timedelta(days=1832)).isoformat()},
            timeout=10, follow_redirects=True)
        response.raise_for_status()
        reader = csv.DictReader(StringIO(response.text))
        if 'observation_date' not in (reader.fieldnames or []):
            raise ValueError('missing dates')
        self.rows = list(reader)
        self.series_until = monotonic() + 900

    def reference(self, etf):
        _, code, series = INDEXES[etf]
        now = now_utc()
        end = expected_last_close('1D',now).astimezone(ET).date().isoformat()
        with self.lock:
            cached = self.references.get(etf)
            if cached and cached[0] == end and monotonic() < cached[1]:
                return cached[2]
            try:
                self._refresh_closes(end)
            except (ValueError, httpx.HTTPError):
                if not self.rows:
                    return dict(code=code, etf=etf, rows=[], factors=[])
            rows = []
            closes = []
            for row in sorted(self.rows, key=lambda r: r['observation_date'])[-1500:]:
                day = row['observation_date']
                if day > end:
                    continue
                try:
                    value = float(row[series])
                except (KeyError, TypeError, ValueError):
                    continue
                if not isfinite(value) or value <= 0 or not (session := bounds(day)):
                    continue
                closes.append(value)
                if len(closes) >= 20:
                    rows.append((int(session[1].timestamp()), value, min(closes[-5:]), max(closes[-5:]),
                                 min(closes[-20:]), max(closes[-20:])))
            factors = chart_factors(self.rows, self.store.bars(etf,'1D'), series, now)
            result = dict(code=code, etf=etf, rows=rows, factors=factors)
            self.references[etf] = (end, min(self.series_until, monotonic()+900), result)
            return result

    def get(self, etf):
        name, code, series = INDEXES[etf]
        end = expected_last_close('1D', now_utc()).astimezone(ET).date()
        start = (end - timedelta(days=7)).isoformat()
        end = end.isoformat()
        with self.lock:
            cached = self.results.get(etf)
            if cached and cached[0] == end and monotonic() < cached[1]:
                return cached[2]
            anchor = None
            warning = ''
            try:
                self._refresh_closes(end)
                provider = MoomooProvider()
                try:
                    provider.connect(self.store.settings()['port'])
                    bars = provider.history(etf, '1D', start=start, end=end, adjusted=False)
                finally:
                    provider.close()
                anchor = match_close(self.rows, bars, series, start, end)
                if not anchor:
                    warning = '最近一周缺少同日的指数与 ETF 收盘数据'
            except (OSError, RuntimeError, ValueError, httpx.HTTPError):
                warning = '暂时无法更新 FRED 或 OpenD 收盘数据'
            if not anchor and cached and (previous := cached[2]['anchor']) and start <= previous['date'] <= end:
                anchor = previous
                warning += '，沿用已核对的收盘数据'
            result = dict(symbol=etf, name=name, code=code, series=series, expected_date=end,
                          anchor=anchor, warning=warning)
            self.results[etf] = (end, monotonic() + (60 if warning else 900), result)
            return result

    def chart(self, etf, tf, bars, now):
        reading = self.get(etf)
        daily = self.store.bars(etf, '1D')
        factors = chart_factors(self.rows, daily, reading['series'], now)
        chart = (period_points(point_bars(daily, factors), tf, now) if tf in ('1W','1M')
                 else point_bars(bars, factors))[-240:]
        _, lines = geometry([b for b in chart if b.get('complete')])
        return dict(code=reading['code'], etf=etf, bars=chart, lines=lines, factors=factors,
                    warning=reading['warning'])

    def cross_levels(self, etf, cutoff):
        calibration = self.reference(etf)
        key = (etf, expected_last_close('60m', cutoff))
        with self.lock:
            cached = self.zone_cache.get(key)
            if cached and cached[0] is calibration and monotonic() < cached[1]:
                return cached[2]
        factors = calibration['factors']
        daily = point_bars(completed(self.store.bars(etf,'1D'), '1D', cutoff), factors)
        hours = point_bars(completed(self.store.bars(etf,'60m'), '60m', cutoff), factors)
        frames = {'1W': weekly(daily), '1D': daily, '60m': hours}
        fresh = {tf: bars for tf,bars in frames.items()
                 if bars and bar_end(bars[-1],tf) == expected_last_close(tf,cutoff)}
        zones = ranked_zones(fresh, {tf:geometry(bars) for tf,bars in fresh.items()}, cutoff)
        result = dict(code=calibration['code'], zones=zones,
                      as_of=max((bar_end(b[-1],tf) for tf,b in fresh.items()),default=None),
                      coverage={TIME_LABELS[tf]:len(fresh.get(tf,[])) for tf in frames})
        with self.lock:
            if len(self.zone_cache) >= 96:
                self.zone_cache.clear()
            self.zone_cache[key] = (calibration, monotonic()+60, result)
        return result

    def last_bar(self, etf, now):
        daily = self.store.bars(etf, '1D')[-10:]
        if not daily or not self.rows:
            return None
        factors = chart_factors(self.rows, daily, INDEXES[etf][2], now)
        last = daily[-1]
        projected = point_bars([last], factors)
        if not projected:
            return None
        end = bounds(last['time'][:10])[1]
        observed = parse_time(last['observed_at']) if last.get('observed_at') else end
        stamp = min(observed, end)
        if stamp > now:
            return None
        basis = factors[bisect_right([t for t,_ in factors],parse_time(last['time']).timestamp())-1]
        return dict(value=projected[0]['close'], time=stamp.isoformat(),
                    basis=datetime.fromtimestamp(basis[0],ET).date().isoformat(),
                    complete=observed >= end)
