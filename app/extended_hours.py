"""On-demand five-minute chart, isolated from the regular-session strategy store."""
from datetime import datetime, time, timedelta
from threading import Lock
from time import monotonic

from .market import ET, bounds, calendar, now_utc, parse_time
from .provider import MoomooProvider, normalize_bars


LABELS = {'overnight': '夜盘', 'pre': '盘前', 'regular': '常规盘', 'post': '盘后'}
FIVE = timedelta(minutes=5)


class LiveFiveMinute:
    """One read-only K_5M subscription per recently viewed symbol."""
    def __init__(self):
        self.lock = Lock()
        self.client = None
        self.port = None
        self.used = {}
        self.cache = {}

    def _close(self):
        if self.client:
            self.client.close()
        self.client = None
        self.used.clear()
        self.cache.clear()

    def close(self):
        with self.lock:
            self._close()

    def expire(self):
        with self.lock:
            idle = [code for code, used in self.used.items() if monotonic()-used > 75]
            if self.client and len(idle)==len(self.used):
                self._close()
            elif idle:
                client=self.client
                ret,_=client.ctx.unsubscribe(['US.'+code for code in idle],[client.mm.SubType.K_5M])
                if ret==client.mm.RET_OK:
                    for code in idle:
                        self.used.pop(code,None)
                        self.cache.pop(code,None)

    def read(self, code, port):
        with self.lock:
            tick=monotonic()
            if self.port!=port:
                self._close()
                self.port=port
            if code in self.used:
                self.used[code]=tick
            saved=self.cache.get(code)
            if saved and tick<saved[0]:
                return saved[1]
            try:
                if self.client is None:
                    self.client=MoomooProvider()
                    self.client.connect(port)
                client=self.client
                mm=client.mm
                if code not in self.used:
                    ret,info=client.ctx.subscribe(['US.'+code],[mm.SubType.K_5M],session=mm.Session.ALL,
                                                 is_first_push=False,subscribe_push=False)
                    if ret!=mm.RET_OK: raise RuntimeError(str(info))
                    self.used[code]=tick
                ret,frame=client.ctx.get_cur_kline('US.'+code,3,mm.KLType.K_5M,mm.AuType.QFQ)
                if ret!=mm.RET_OK: raise RuntimeError(str(frame))
                received=now_utc()
                rows=normalize_bars(frame.to_dict('records'),'5m',all_sessions=True)
                rows=[dict(b,complete=parse_time(b['time'])+FIVE+timedelta(seconds=3)<=received)
                      for b in rows if parse_time(b['time'])<=received]
                result=(rows,None)
            except Exception as exc:
                if not self.used or code in self.used:
                    self._close()
                result=([], '实时五分钟行情暂不可用：'+str(exc)[:120])
            self.cache[code]=(tick+(20 if result[1] else 2),result)
            return result


def chart_day(now):
    local = now.astimezone(ET)
    day = local.date()
    tomorrow = day + timedelta(days=1)
    if local.hour >= 20 and bounds(tomorrow.isoformat()):
        return tomorrow
    return calendar().date_to_session(day, direction='previous').date()


def intervals(day):
    opening, closing = bounds(day.isoformat())
    closing = closing.astimezone(ET)
    points = [datetime.combine(day-timedelta(days=1), time(20), ET),
              datetime.combine(day, time(4), ET), opening.astimezone(ET), closing,
              closing + timedelta(hours=4)]
    return [(name, start, end) for name, start, end in zip(LABELS, points, points[1:])]


def session_clock(now):
    slots = intervals(chart_day(now))
    return next((LABELS[name] for name, start, end in slots if start <= now < end), '休市')


def session_view(symbol, day, records, now, error=None):
    # OpenD can return a forming candle or repeat page boundaries.
    unique = {parse_time(row['time']): row for row in records}
    slots = intervals(day)
    # The history request already covers the preceding calendar day's regular
    # and postmarket bars. Only seed across an adjacent, open session.
    prior_day=day-timedelta(days=1)
    prior_hours=bounds(prior_day.isoformat())
    history=[]
    if prior_hours and prior_hours[1]+timedelta(hours=4)==slots[0][1]:
        start=datetime.combine(prior_day,time(4),ET)
        history=[unique[t] for t in sorted(unique) if start<=t<slots[0][1]]
    bars, summaries = [], []
    for name, start, end in slots:
        rows = [dict(unique[t], session=name, complete=True) for t in sorted(unique)
                if start <= t and t+FIVE <= min(now-timedelta(seconds=3), end)]
        bars.extend(rows)
        summary = dict(id=name, label=LABELS[name], start=start.isoformat(), end=end.isoformat(),
                       count=len(rows), status='尚未开始' if now < start else '暂无已收盘数据')
        if rows:
            first, last = rows[0], rows[-1]
            as_of = parse_time(last['time']) + FIVE
            summary.update(open=first['open'], close=last['close'], high=max(b['high'] for b in rows),
                           low=min(b['low'] for b in rows), volume=sum(b['volume'] for b in rows),
                           as_of=as_of.isoformat(), first_at=first['time'],
                           status='时段已结束' if now >= end else '最近数据滞后' if now-as_of >= FIVE*2 else '更新中')
        summaries.append(summary)
    return dict(symbol=symbol, trade_date=day.isoformat(), timeframe='5m', source='moomoo OpenD · 前复权',
                clock=session_clock(now), checked_at=now.astimezone(ET).isoformat(),
                latest_trade_date=chart_day(now).isoformat(), sessions=summaries, bars=bars, momentum_history=history,error=error)


class ExtendedFeed:
    def __init__(self, store):
        self.store = store
        self.lock = Lock()
        self.cache = {}

    def read(self, code, day=None):
        now = now_utc()
        day = day or chart_day(now)
        if day > chart_day(now) or not bounds(day.isoformat()):
            raise ValueError('请选择已开始的美股交易日')
        port = self.store.settings()['port']
        key = (port, code, day)
        with self.lock:
            saved = self.cache.get(key)
            if not saved or monotonic() >= saved[0]:
                client = MoomooProvider()
                records, error = [], None
                try:
                    client.connect(port)
                    records = client.history(code, '5m', start=(day-timedelta(days=1)).isoformat(),
                                             end=day.isoformat(), all_sessions=True)
                    records = [b for b in records if parse_time(b['time'])+FIVE+timedelta(seconds=3) <= now]
                except (RuntimeError, OSError, ValueError) as exc:
                    error = 'OpenD 扩展行情不可用 · '+str(exc)[:180]
                finally:
                    client.close()
                ttl = 86400 if not error and records and now > intervals(day)[-1][2]+FIVE else 30
                if len(self.cache) >= 64:
                    self.cache.pop(next(iter(self.cache)))
                self.cache[key] = (monotonic()+ttl, records, error)
            _, records, error = self.cache[key]
        return session_view(code, day, records, now, error)


def analysis_context(view, selected='all'):
    rows = [dict(s,is_regular=s['id']=='regular') for s in view['sessions'] if selected in ('all', s['id'])]
    return dict(trade_date=view['trade_date'], timezone='America/New_York', source=view['source'],
                period='已收盘五分钟线', selected=LABELS.get(selected, '全时段'), sessions=rows,
                current_clock=view['clock'], current_is_regular=view['clock']=='常规盘',
                clock_observed_at=view['checked_at'], source_error=view['error'],
                as_of=max((s['as_of'] for s in rows if s['count']), default=None))
