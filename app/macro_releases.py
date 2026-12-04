"""Published macro releases with before/after vintages, independent of all scores."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import date, datetime, timedelta
from html import unescape
from html.parser import HTMLParser
from io import StringIO
import json
from math import isfinite
import re
from threading import Lock, Thread
from zoneinfo import ZoneInfo

import httpx

from .market import ET, now_utc


# title, series, transform, unit, precision. Index-derived changes are rounded to
# the headline precision; both vintages always use identical transformations.
GROUPS = {
    'employment': dict(title='非农就业报告', rid=50, agency='BLS', anchor='PAYEMS', frequency='month',
        url='https://www.bls.gov/news.release/empsit.htm', metrics=[
            ('新增非农就业', 'PAYEMS', 'jobs', '万人', 1),
            ('失业率', 'UNRATE', 'level', '%', 1),
            ('平均时薪环比', 'CES0500000003', 'mom', '%', 1),
            ('平均时薪同比', 'CES0500000003', 'yoy', '%', 1)]),
    'cpi': dict(title='消费者价格指数 CPI', rid=10, agency='BLS', anchor='CPIAUCSL', frequency='month',
        url='https://www.bls.gov/news.release/cpi.htm', metrics=[
            ('CPI 环比（季调）', 'CPIAUCSL', 'mom', '%', 1),
            ('CPI 同比（未季调）', 'CPIAUCNS', 'yoy', '%', 1),
            ('核心 CPI 环比（季调）', 'CPILFESL', 'mom', '%', 1),
            ('核心 CPI 同比（未季调）', 'CPILFENS', 'yoy', '%', 1)]),
    'ppi': dict(title='生产者价格指数 PPI', rid=46, agency='BLS', anchor='PPIFIS', frequency='month',
        url='https://www.bls.gov/news.release/ppi.htm', metrics=[
            ('最终需求 PPI 环比（季调）', 'PPIFIS', 'mom', '%', 1)]),
    'pce': dict(title='个人收入与支出 · PCE', rid=54, agency='BEA', anchor='PCEPI', frequency='month',
        url='https://www.bea.gov/data/income-saving/personal-income', metrics=[
            ('PCE 物价环比', 'PCEPI', 'mom', '%', 1),
            ('PCE 物价同比', 'PCEPI', 'yoy', '%', 1),
            ('核心 PCE 环比', 'PCEPILFE', 'mom', '%', 1),
            ('核心 PCE 同比', 'PCEPILFE', 'yoy', '%', 1),
            ('实际消费支出环比', 'DPCERA3M086SBEA', 'mom', '%', 1)]),
    'gdp': dict(title='国内生产总值 GDP', rid=53, agency='BEA', anchor='GDPC1', frequency='quarter',
        url='https://www.bea.gov/data/gdp/gross-domestic-product', metrics=[
            ('实际 GDP 环比年化', 'GDPC1', 'annualized', '%', 1)]),
    'retail': dict(title='零售销售', rid=9, agency='美国人口普查局', anchor='RSAFS', frequency='month',
        url='https://www.census.gov/retail/index.html', metrics=[
            ('零售及餐饮销售环比（季调）', 'RSAFS', 'mom', '%', 1)]),
    'claims': dict(title='初请失业金', rid=180, agency='美国劳工部', anchor='ICSA', frequency='week',
        url='https://www.dol.gov/ui/data.pdf', metrics=[
            ('首次申领失业金人数（季调）', 'ICSA', 'claims', '万人', 1)]),
}
CACHE = 'macro_release_snapshots_v1'
CENTRAL = ZoneInfo('America/Chicago')
MONTHS = {name:i for i,name in enumerate(('January','February','March','April','May','June',
    'July','August','September','October','November','December'),1)}


class Text(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.parts=[]
        self.feed(content)
    def handle_data(self,data): self.parts.append(data)


def plain(content):
    return ' '.join(' '.join(Text(content).parts).split())


def calendar_events(content, rid):
    """FRED's calendar explicitly uses US Central, including daylight savings."""
    events=[]
    current=None
    for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>',content,re.S|re.I):
        text=plain(row)
        match=re.search(r'(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\s+([A-Za-z]+)\s+(\d{1,2}),\s+(\d{4})',text)
        if match:
            current=date(int(match[3]),MONTHS[match[1]],int(match[2]))
        link=re.search(r'<a\b[^>]*href=["\'](?:https://fred.stlouisfed.org)?/release\?rid='+str(rid)+r'["\'][^>]*>(.*?)</a>',row,re.S|re.I)
        if not link or current is None:
            continue
        clock=re.search(r'\b(\d{1,2}):(\d{2})\s*(am|pm)\b',text,re.I)
        if not clock:
            # Do not invent a publication time from a date-only source.
            continue
        hour=int(clock[1])%12+(12 if clock[3].lower()=='pm' else 0)
        at=datetime(current.year,current.month,current.day,hour,int(clock[2]),tzinfo=CENTRAL).astimezone(ET)
        events.append(dict(at=at.isoformat(),title=plain(link[1])))
    if not events:
        raise ValueError('发布日历未返回可核对的日期和时间')
    return sorted({e['at']:e for e in events}.values(),key=lambda e:e['at'])


def modified_time(content):
    for block in re.findall(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',content,re.S|re.I):
        try:
            item=json.loads(block)
            stamp=datetime.fromisoformat(item.get('dateModified',''))
            if stamp.tzinfo:
                return stamp
        except (ValueError,TypeError,AttributeError):
            continue
    raise ValueError('无法核对来源更新时间')


def parse_vintages(content, pairs):
    reader=csv.DictReader(StringIO(content.lstrip('\ufeff')))
    columns={(code,day):code+'_'+day.replace('-','') for code,day in pairs}
    if not all(col in (reader.fieldnames or []) for col in columns.values()):
        raise ValueError('数据版本列不完整')
    result={key:{} for key in columns}
    for row in reader:
        observed=date.fromisoformat(row['observation_date']).isoformat()
        for key,column in columns.items():
            raw=row.get(column,'')
            if raw in ('','.'): continue
            value=float(raw)
            if isfinite(value) and observed<=key[1]:
                result[key][observed]=value
    return result


def offset_period(day, months):
    d=date.fromisoformat(day)
    m=d.year*12+d.month-1+months
    return date(m//12,m%12+1,1).isoformat()


def previous_period(day, frequency):
    if frequency=='week': return (date.fromisoformat(day)-timedelta(days=7)).isoformat()
    return offset_period(day,-3 if frequency=='quarter' else -1)


def value_at(points, period, transform):
    value=points.get(period)
    if value is None: return None
    if transform=='level': return value
    if transform=='claims': return value/10000
    lag=-12 if transform=='yoy' else -3 if transform=='annualized' else -1
    previous=points.get(offset_period(period,lag))
    if previous is None: return None
    if transform=='jobs': return (value-previous)/10
    if previous<=0: return None
    return ((value/previous)**(4 if transform=='annualized' else 1)-1)*100


def metric_row(metric, period, frequency, before, after):
    title,code,transform,unit,digits=metric
    prior=previous_period(period,frequency)
    def rounded(points,day):
        value=value_at(points,day,transform)
        return (round(value,digits) or 0.) if value is not None else None
    actual=rounded(after,period)
    old=rounded(before,prior)
    revised=rounded(after,prior)
    revisions=[]
    for day in (prior,previous_period(prior,frequency)):
        a,b=rounded(before,day),rounded(after,day)
        if a is not None and b is not None and a!=b:
            revisions.append(dict(period=day,before=a,after=b))
    missing_note='' if actual is not None else '本期序列尚无读数' if period not in after else '缺少可比基期，无法计算本期变化率'
    return dict(title=title,code=code,unit=unit,digits=digits,period=period,actual=actual,actual_note=missing_note,
                previous_period=prior,previous=old,revised_previous=revised,
                revision_status='unavailable' if old is None or revised is None else 'unchanged' if old==revised else 'revised',
                prior_estimate=rounded(before,period) if frequency=='quarter' else None,
                revisions=revisions,source='https://fred.stlouisfed.org/series/'+code)


class MacroReleases:
    def __init__(self, store):
        self.store=store
        self.lock=Lock()
        self.busy=False

    def fetch(self, code, now):
        config=GROUPS[code]
        with httpx.Client(timeout=15,follow_redirects=True) as client:
            response=client.get('https://fred.stlouisfed.org/releases/calendar',params={
                'rid':config['rid'],'vs':(now.astimezone(ET).date()-timedelta(days=120)).isoformat(),
                've':now.astimezone(ET).date().isoformat(),'view':'list'})
            response.raise_for_status()
            events=calendar_events(response.text,config['rid'])
            past=[e for e in events if datetime.fromisoformat(e['at'])<=now]
            future=next((e for e in events if datetime.fromisoformat(e['at'])>now),None)
            if not past: raise ValueError('近期暂无可核对的已发布日程')
            event=past[-1]
            published=datetime.fromisoformat(event['at'])
            report=dict(id=code+'@'+event['at'],group=code,title=config['title'],agency=config['agency'],
                        published=event['at'],source=config['url'],calendar_source='https://fred.stlouisfed.org/releases/calendar?rid='+str(config['rid']),
                        checked=now.isoformat(),frequency=config['frequency'],status='pending',rows=[],period=None,
                        next_release=future['at'] if future else None)
            metadata=client.get('https://fred.stlouisfed.org/series/'+config['anchor'])
            metadata.raise_for_status()
            updated=modified_time(metadata.text)
            report['source_updated']=updated.isoformat()
            if updated<published or updated>now:
                return dict(report,note='已到计划发布时间，等待来源同步本期数据。')
            before_day=(published.date()-timedelta(days=1)).isoformat()
            after_day=updated.astimezone(ET).date().isoformat()
            codes=sorted({m[1] for m in config['metrics']})
            pairs=[(s,d) for s in codes for d in (before_day,after_day)]
            response=client.get('https://alfred.stlouisfed.org/graph/alfredgraph.csv',params={
                'id':','.join(s for s,d in pairs),'vintage_date':','.join(d for s,d in pairs)})
            response.raise_for_status()
            data=parse_vintages(response.text,pairs)
            anchor=data[config['anchor'],after_day]
            previous=data[config['anchor'],before_day]
            period=max(anchor,default=None)
            if period is None or (config['frequency']!='quarter' and period<=max(previous,default='')):
                return dict(report,note='发布日历已有本期事件，数据版本尚未包含新一期读数。')
            rows=[metric_row(m,period,config['frequency'],data[m[1],before_day],data[m[1],after_day]) for m in config['metrics']]
            return dict(report,status='ready' if all(r['actual'] is not None for r in rows) else 'partial',
                        period=period,rows=rows,before_vintage=before_day,after_vintage=after_day,
                        note='前期原值取发布前一日版本；前期修订值取本次发布后版本。变化率由对应序列按相同口径计算。')

    def refresh(self,now):
        try:
            cache=self.store.get(CACHE,{})
            records={r['id']:r for r in cache.get('items',[])}
            errors={}
            with ThreadPoolExecutor(max_workers=4) as pool:
                tasks={pool.submit(self.fetch,code,now):code for code in GROUPS}
                for task in as_completed(tasks):
                    code=tasks[task]
                    try:
                        report=task.result()
                        old=records.get(report['id'])
                        if old and old['status']=='ready' and report['status']!='ready':
                            raise ValueError('来源暂未返回已保存的完整版本')
                        records[report['id']]=report
                    except (httpx.HTTPError,ValueError,KeyError,TypeError,OverflowError) as error:
                        errors[code]='来源暂不可用' if isinstance(error,httpx.HTTPError) else str(error)
            # Retain up to two releases per group, preserving the old report during outages.
            items=[]
            for code in GROUPS:
                group=sorted((r for r in records.values() if r['group']==code),key=lambda r:r['published'],reverse=True)
                items.extend(group[:2])
            self.store.set(CACHE,dict(checked=now.isoformat(),items=items,errors=errors))
        finally:
            with self.lock: self.busy=False

    def peek(self):
        cache=self.store.get(CACHE,{})
        errors=cache.get('errors',{})
        checked=cache.get('checked')
        expired=not checked or (now_utc()-datetime.fromisoformat(checked)).total_seconds()>3600
        items=sorted((dict(r,cached=r['group'] in errors or expired) for r in cache.get('items',[])),key=lambda r:r['published'],reverse=True)
        return dict(checked=cache.get('checked'),items=items,busy=self.busy,
                    errors=[dict(group=k,title=GROUPS[k]['title'],message=v) for k,v in errors.items()],
                    coverage=[GROUPS[k]['title'] for k in GROUPS])

    def read(self,refresh=False):
        now=now_utc()
        cache=self.store.get(CACHE,{})
        checked=cache.get('checked')
        age=(now-datetime.fromisoformat(checked)).total_seconds() if checked else float('inf')
        with self.lock:
            if not self.busy and age>=(30 if refresh else 300):
                self.busy=True
                Thread(target=self.refresh,args=(now,),daemon=True).start()
        return self.peek()
