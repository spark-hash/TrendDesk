"""Public, dated evidence for the workbench's AI analysis routes."""
import csv
from datetime import date, timedelta
from io import BytesIO, StringIO
from zipfile import BadZipFile, ZipFile

import httpx

from .filings import financials
from .macro import BUBBLE, SERIES, analysis_context, indicator
from .market import ET, calendar, completed, expected_last_close, now_utc


def benchmarks(store, at):
    day=expected_last_close('1D',at).astimezone(ET).date()
    dates=[s.date().isoformat() for s in calendar().sessions_window(str(day),-6)]
    result={}
    for symbol in ('SPY','QQQ'):
        bars=store.bars(symbol,'1D')
        closes={b['time'][:10]:b['close'] for b in completed(bars,'1D',at) if b['close']>0}
        if all(d in closes for d in dates):
            last=closes[dates[-1]]
            result[symbol]=dict(date=dates[-1],close=last,change_1d_pct=round(100*(last/closes[dates[-2]]-1),2),
                                change_5d_pct=round(100*(last/closes[dates[0]]-1),2))
    return result


def historical_macro(store, vintage):
    key='ai_macro_vintage_'+vintage.isoformat()
    cached=store.get(key,None)
    if cached is not None: return cached
    codes=list(SERIES)
    params=dict(id=','.join(codes),vintage_date=','.join([vintage.isoformat()]*len(codes)),
                cosd=str(vintage-timedelta(days=520)),coed=str(vintage))
    result=dict(vintage=str(vintage),source='ALFRED',indicators=[],unavailable=[])
    try:
        response=httpx.get('https://alfred.stlouisfed.org/graph/alfredgraph.csv',params=params,timeout=8,follow_redirects=True)
        response.raise_for_status()
        if response.content.startswith(b'PK\x03\x04'):
            # ALFRED splits mixed-frequency exports into one CSV per frequency.
            with ZipFile(BytesIO(response.content)) as archive:
                tables=[archive.read(f).decode('utf-8-sig') for f in archive.infolist()
                        if f.filename.endswith('.csv') and f.file_size<=4_000_000]
        else:
            tables=[response.text.lstrip('\ufeff')]
        rows=[r for table in tables for r in csv.DictReader(StringIO(table))]
    except (httpx.HTTPError,csv.Error,BadZipFile,UnicodeError):
        rows=[]
    for code in codes:
        label=code+'_'+vintage.strftime('%Y%m%d')
        try:
            content='observation_date,'+code+'\n'+'\n'.join(r['observation_date']+','+(r[label] or '') for r in rows if label in r)
            item=indicator(code,content,vintage)
            if (vintage-date.fromisoformat(item['date'])).days>SERIES[code][2]: raise ValueError
            result['indicators'].append(item)
        except (KeyError,ValueError,TypeError):
            result['unavailable'].append(SERIES[code][0])
    if not result['unavailable']: store.set(key,result)
    return result


class AnalysisBackground:
    def __init__(self,store,macro,studies):
        self.store,self.macro,self.studies=store,macro,studies

    def market(self,environment=None,*,bubble_detail=False):
        context=analysis_context(environment if environment is not None else self.macro.read())
        if not bubble_detail:
            context['indicators']=[{k:v for k,v in m.items() if k!='detail'} if m.get('code')==BUBBLE else m
                                   for m in context['indicators']]
        context['benchmark_returns']=benchmarks(self.store,now_utc())
        return context

    def stock(self,code,*,study=None,cutoff=None):
        if cutoff:
            vintage=cutoff.astimezone(ET).date()-timedelta(days=1)
            macro=historical_macro(self.store,vintage)
            macro=dict(macro,benchmark_returns=benchmarks(self.store,cutoff))
            if code in ('SPY','QQQ'):
                return dict(macro=macro,asset_type='大盘ETF',background_cutoff=cutoff.isoformat())
            cards,note=financials(self.store,code,now_utc(),as_of=vintage)
            return dict(macro=macro,fundamentals=cards,financial_source_status=note,
                        background_cutoff=cutoff.isoformat(),fundamentals_as_of=str(vintage))
        macro=self.market()
        if code in ('SPY','QQQ'):
            return dict(macro=macro,asset_type='大盘ETF')
        if study is None or 'fundamental' not in study['sections']:
            study=self.studies.read(code,'1D','fundamental')
        cards=study['sections'].get('fundamental',{})
        if cards.get('overview',{}).get('status')=='无普通股估值数据' and len(cards)==1:
            return dict(macro=macro,asset_type='无普通股估值的标的',financial_source_status='公司盈利估值口径不适用或数据未提供')
        note=study['errors'].get('fundamental')
        return dict(macro=macro,fundamentals=cards,fundamentals_as_of=study['times'].get('fundamental'),
                    financial_source_status=('部分公司数据未刷新，按各项已有观测日期解读' if note and cards else
                                             None if cards else '暂无可用公司数据'))
