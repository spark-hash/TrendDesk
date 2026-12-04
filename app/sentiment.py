"""Public sentiment readings, compared with prior daily observations only."""
from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from io import StringIO
from math import isfinite
from threading import Lock

import httpx
import exchange_calendars as xcals

from .market import ET, bounds, expected_last_close, market_status, now_utc
from .market_sources import cboe


VOL = ('VIX', 'VXN', 'VXSMH')
TITLES = dict(VIX='标普 500 波动率', VXN='纳指 100 波动率', VXSMH='半导体波动率',
              CNN='美股恐慌与贪婪', BTC='加密恐慌与贪婪')
CNN_DATA = 'https://production.dataviz.cnn.io/index/fearandgreed/graphdata/2021-01-01'
CRYPTO_DATA = 'https://api.alternative.me/fng/'
QUOTE_URL = 'https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol'


def volatility_quotes(now):
    response=httpx.get(QUOTE_URL,params={'symbols':'|'.join('.'+code for code in VOL),'output':'json',
                       'noform':'1','requestMethod':'itv'},headers={'User-Agent':'TrendDesk/1.0'},
                       follow_redirects=True,timeout=7)
    response.raise_for_status()
    rows=response.json()['FormattedQuoteResult']['FormattedQuote']
    session=bounds(now.astimezone(ET).date().isoformat())
    quotes={}
    for row in rows:
        try:
            code=row['symbol'].removeprefix('.')
            value=float(row['last'])
            stamp=datetime.fromisoformat(row['last_time'])
            if (code not in VOL or str(row['code'])!='0' or not isfinite(value) or value<=0 or
                    not stamp.tzinfo or not session or not session[0]<=stamp<session[1] or
                    stamp>now_utc()+timedelta(seconds=5)):
                continue
            quotes[code]=dict(value=value,at=stamp.astimezone(ET).isoformat(),
                              delayed=code=='VXN' or str(row.get('realTime')).lower()!='true')
        except (ValueError,TypeError,KeyError,AttributeError):
            continue
    return quotes

@lru_cache(maxsize=1)
def equity_sessions():
    # Provider archives can include holiday observations. Match the macro trading-day windows.
    sessions = xcals.get_calendar('XNYS', start='1989-01-01', end='2040-12-31').sessions
    return frozenset(sessions.strftime('%Y-%m-%d'))


def fetch_series(code, now, cnn_start=None):
    last_close = expected_last_close('1D', now).astimezone(ET).date().isoformat()
    with httpx.Client(timeout=10, follow_redirects=True, headers={'User-Agent':'TrendDesk/1.0'}) as client:
        if code in VOL:
            source = 'Cboe'
            url = 'https://www.cboe.com/us/indices/dashboard/'+code.lower()+'/'
            try:
                values = cboe(client, code)
            except (httpx.HTTPError, ValueError, KeyError):
                if code == 'VXSMH':
                    raise
                key = code+'CLS'
                response = client.get('https://fred.stlouisfed.org/graph/fredgraph.csv', params={'id':key})
                response.raise_for_status()
                values = {row['observation_date']:float(row[key]) for row in csv.DictReader(StringIO(
                    response.text.lstrip('\ufeff'))) if row[key] not in ('.','')}
                source, url = 'FRED · Cboe', 'https://fred.stlouisfed.org/series/'+key
            points = {d:v for d,v in values.items() if d<=last_close and d in equity_sessions() and isfinite(v) and v>0}
            return dict(points=points, source=source, url=url)
        cnn_url=CNN_DATA.rsplit('/',1)[0]+'/'+cnn_start if cnn_start else CNN_DATA
        response = client.get(cnn_url) if code=='CNN' else client.get(CRYPTO_DATA, params={'limit':0})
        response.raise_for_status()
        raw = response.json()
        points = {}
        if code=='CNN':
            for row in raw['fear_and_greed_historical']['data']:
                stamp = datetime.fromtimestamp(row['x']/1000, timezone.utc)
                # Midnight UTC encodes a session date. Other timestamps are intraday snapshots.
                if stamp.hour or stamp.minute or stamp.second or stamp.microsecond:
                    continue
                day = stamp.date().isoformat()
                if day<=last_close and day in equity_sessions() and row['y'] is not None and 0<=row['y']<=100:
                    points[day] = float(row['y'])
            latest = raw['fear_and_greed']
            stamp = datetime.fromisoformat(latest['timestamp']).astimezone(ET)
            if stamp>now or not 0<=latest['score']<=100:
                raise ValueError('CNN 读数时间或分值异常')
            day = stamp.date().isoformat()
            session = bounds(day)
            live = dict(date=day,value=float(latest['score']),updated=stamp.isoformat(),band=latest['rating'])
            if session and stamp>=session[1] and day<=last_close:
                points[day] = live['value']
            elif session and stamp<session[1]:
                points.pop(day,None)
            return dict(points=points, latest=live, source='CNN Business', url='https://www.cnn.com/markets/fear-and-greed')
        for row in raw['data']:
            stamp = datetime.fromtimestamp(int(row['timestamp']), timezone.utc)
            value = float(row['value'])
            if stamp<=now and 0<=value<=100:
                points[stamp.date().isoformat()] = (value,stamp.isoformat(),row['value_classification'],row.get('time_until_update'))
        day = max(points)
        value,updated,band,remaining = points[day]
        expected=datetime.fromisoformat(updated)+timedelta(days=1)
        supplied=str(remaining).isdigit() and 0<int(remaining)<=86400 and day==now.date().isoformat()
        next_update=now+timedelta(seconds=int(remaining)) if supplied else expected
        return dict(points={d:p[0] for d,p in points.items()},latest=dict(date=day,value=value,updated=updated,band=band),
                    next_update=next_update.isoformat(),estimated_schedule=not supplied,
                    source='Alternative.me', url='https://alternative.me/crypto/fear-and-greed-index/')


def percentile(values, value):
    ordered = sorted(values)
    return round(50*(bisect_left(ordered,value)+bisect_right(ordered,value))/len(ordered),1)


def window_stats(history, day, value, year):
    # Prevent patches of missing data from silently turning a one-year view into several years.
    result = {}
    for key,n in [('1y',year),('3y',3*year),('all',None)]:
        prior = history[-n:] if n else history
        ready = len(prior)>= (n or 30)
        if ready and n:
            ready = (date.fromisoformat(day)-date.fromisoformat(prior[0][0])).days <= (n//year)*366+20
        result[key] = dict(rank=percentile([v for _,v in prior],value) if ready else None,
                           n=len(prior),start=prior[0][0] if prior else None,end=prior[-1][0] if prior else None)
    return result


def week_start(day, crypto=False):
    if crypto:
        return (date.fromisoformat(day)-timedelta(days=7)).isoformat()
    sessions=sorted(d for d in equity_sessions() if d<day)
    return sessions[-5] if len(sessions)>=5 else None


def reading(code, record, now):
    base = dict(code=code,title=TITLES[code],checked=record['checked'],error=record.get('error'))
    data = record.get('data')
    if not data:
        return base
    series = data['points']
    closed = max(series)
    latest = data.get('latest',{})
    day = max(latest.get('date',''),closed)
    latest = latest if latest.get('date')==day else {}
    value = latest.get('value',series.get(day))
    year = 365 if code=='BTC' else 252
    previous_week=week_start(day,code=='BTC')
    prior = sorted((d,v) for d,v in series.items() if d<day)
    ranks = window_stats(prior,day,value,year)
    expected = now.date() if code=='BTC' else expected_last_close('1D',now).astimezone(ET).date()
    base.update(date=day,value=value,source=data['source'],url=data['url'],updated=latest.get('updated'),
                band=latest.get('band'),provisional=day>closed,stale=day<expected.isoformat(),
                history_start=min(series),ranks=ranks,change=value-prior[-1][1] if prior else None,
                week=value-series[previous_week] if previous_week in series else None,week_start=previous_week,
                history=(prior+[(day,value)])[-60:])
    if day>closed:
        base['closed']=dict(date=closed,value=series[closed],rank=window_stats(prior[:-1],closed,series[closed],year)['1y']['rank'])
    if code=='BTC':
        base.update(next_update=data.get('next_update'),estimated_schedule=data.get('estimated_schedule',True))
    # Count consecutive days in the same outer decile, using only information preceding each day.
    rank=ranks['1y']['rank']
    if rank is not None and (rank<=10 or rank>=90):
        rows=prior+[(day,value)]
        count=0
        for i in range(len(rows)-1,year-1,-1):
            window=rows[i-year:i]
            if (date.fromisoformat(rows[i][0])-date.fromisoformat(window[0][0])).days>386:
                break
            r=percentile([v for _,v in window],rows[i][1])
            if (rank<=10 and r>10) or (rank>=90 and r<90):
                break
            count+=1
        base['extreme_days']=count
    return base


def compare(records):
    series=[records[c].get('data',{}).get('points',{}) for c in VOL]
    days=sorted(set.intersection(*(set(s) for s in series)))
    if len(days)<253:
        return None
    latest=days[-1]
    if (date.fromisoformat(latest)-date.fromisoformat(days[-253])).days>386:
        return None
    ranks={code:percentile([s[d] for d in days[-253:-1]],s[latest]) for code,s in zip(VOL,series)}
    start=week_start(latest)
    changes={code:round(s[latest]-s[start],3) if start in s else None for code,s in zip(VOL,series)}
    return dict(date=latest,start=days[-253],n=252,ranks=ranks,week_start=start,week_changes=changes)


def analysis_context(view, window):
    items=[]
    for item in view['items']:
        code=item['code']
        entry={k:item.get(k) for k in ('code','title','date','updated','value','band','week_start','week','stale','error')}
        for key in ('value','week'):
            if entry[key] is not None:
                entry[key]=round(entry[key],2)
        if entry['band']:
            entry['band']={'extreme fear':'极度恐慌','fear':'恐慌','neutral':'中性','greed':'贪婪',
                           'extreme greed':'极度贪婪'}.get(entry['band'].lower(),entry['band'])
        kind='常规盘收盘'
        if code=='BTC':
            kind='UTC 自然日日值'
        elif item.get('provisional'):
            kind='盘中暂值'
            stamp=item.get('updated')
            session=bounds(item['date'])
            if stamp and session and datetime.fromisoformat(stamp)<session[0]:
                kind='盘前暂值'
        entry.update(kind=kind if item.get('value') is not None else '无读数',
                     percentile=item.get('ranks',{}).get(window),
                     week_unit='分 / 7 个自然日' if code=='BTC' else '分 / 5 个交易日' if code=='CNN' else '点 / 5 个交易日')
        if item.get('closed'):
            closed=item['closed']
            entry['previous_close']={'date':closed['date'],'value':round(closed['value'],2),'one_year_percentile':closed['rank']}
        items.append(entry)
    comparison=view['comparison']
    if comparison:
        ranks=comparison['ranks']
        comparison=dict(comparison,相对压力居首=[code for code in VOL if ranks[code]==max(ranks.values())],
                        historical_only=any(i['stale'] or i['error'] or i['date']!=comparison['date']
                                            for i in items if i['code'] in VOL))
    return dict(focus='market_sentiment',as_of=max(i['checked'] for i in view['items']),
                window={'1y':'近一年','3y':'近三年','all':'全部可用历史'}[window],
                comparison_one_year_close=comparison,indicators=items)


class Sentiment:
    def __init__(self,store):
        self.store=store
        self.locks={code:Lock() for code in TITLES}
        self.quote_lock=Lock()
        self.batches={}
        self.view_lock=Lock()
        self.recent_views={}

    def displayed_view(self,key):
        with self.view_lock:
            cached=self.recent_views.get(key)
            if cached and now_utc()-cached[0]<timedelta(minutes=3):
                return cached[1]
        view=self.read()
        return view if view['snapshot_id']==key else None

    def intraday(self):
        with self.quote_lock:
            now=now_utc()
            market=market_status(now)
            if not market['open']:
                self.batches.clear()
                return dict(open=False,items={},next_check=market['next_open'])
            previous=next(reversed(self.batches.values()),{})
            if previous and now<datetime.fromisoformat(previous['next_check']):
                return previous
            day=now.astimezone(ET).date().isoformat()
            try:
                fresh=volatility_quotes(now)
            except (httpx.HTTPError,ValueError,KeyError,TypeError,AttributeError):
                fresh={}
            items={}
            for code in VOL:
                old=previous.get('items',{}).get(code)
                quote=fresh.get(code)
                if old and old['at'][:10]==day and (not quote or old['at']>quote['at']):
                    quote=dict(old,cached=True)
                if quote:
                    age=(now-datetime.fromisoformat(quote['at'])).total_seconds()
                    items[code]=dict(quote,stale=bool(quote.get('cached')) or age>(1200 if quote['delayed'] else 120))
            key=now.isoformat()
            due=min(now+timedelta(seconds=15),datetime.fromisoformat(market['close']))
            batch=dict(open=True,items=items,checked=key,next_check=due.isoformat(),batch_id=key,
                       previous_close_date=expected_last_close('1D',now).astimezone(ET).date().isoformat())
            self.batches[key]=batch
            if len(self.batches)>12:
                del self.batches[next(iter(self.batches))]
            return batch

    def quote_snapshot(self,key):
        with self.quote_lock:
            batch=self.batches.get(key)
            if batch and now_utc()-datetime.fromisoformat(key)<timedelta(minutes=3):
                return batch

    def series(self,code,now,refresh=False):
        key='market_sentiment_v1_'+code
        with self.locks[code]:
            record=self.store.get(key,{})
            if record:
                age=(now-datetime.fromisoformat(record['checked'])).total_seconds()
                if code=='BTC':
                    due=record.get('data',{}).get('next_update')
                    if due and now<datetime.fromisoformat(due) and not record.get('error'):
                        return record
                    if (due or record.get('error')) and age<60:
                        return record
                elif age < (60 if code=='CNN' else 30 if refresh else 900):
                    return record
            try:
                old=record.get('data',{})
                if code=='CNN' and old.get('points') and record['checked'][:10]==now.date().isoformat():
                    # Refresh recent official observations including any corrections to the previous close.
                    start=(date.fromisoformat(max(old['points']))-timedelta(days=7)).isoformat()
                    data=fetch_series(code,now,cnn_start=start)
                    if data['points']:
                        data['points']={d:v for d,v in old['points'].items() if d<start} | data['points']
                else:
                    data=fetch_series(code,now)
                if not data['points']:
                    raise ValueError('无有效历史')
                if old and max(data['points'])<max(old['points']):
                    raise ValueError('上游历史倒退')
                if data.get('latest',{}).get('updated','') < old.get('latest',{}).get('updated',''):
                    raise ValueError('上游更新时间倒退')
                record={'data':data}
            except (httpx.HTTPError,ValueError,KeyError,TypeError,OverflowError,IndexError):
                record['error']='来源暂未刷新' if record.get('data') else '暂未取得来源数据'
            record['checked']=now.isoformat()
            self.store.set(key,record)
            return record

    def read(self,refresh=False):
        now=now_utc()
        with ThreadPoolExecutor(max_workers=len(TITLES)) as pool:
            records=dict(zip(TITLES,pool.map(lambda code:self.series(code,now,refresh),TITLES)))
        view=dict(items=[reading(c,r,now) for c,r in records.items()],comparison=compare(records))
        view['snapshot_id']=hashlib.sha256(json.dumps(view,sort_keys=True,allow_nan=False).encode()).hexdigest()[:20]
        with self.view_lock:
            self.recent_views[view['snapshot_id']]=(now,view)
            if len(self.recent_views)>8:
                del self.recent_views[next(iter(self.recent_views))]
        return view
