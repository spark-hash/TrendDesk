"""Daily market dashboard. Readers get the last complete generation during refreshes."""
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock, Thread
from time import monotonic

import httpx
import pandas as pd

from .market import ET, calendar, expected_last_close, now_utc
from .market_difficulty import difficulty_reading
from .market_history import HORIZONS, SIDES, REPORT_VERSION, analogues, backtest, daily_records, forward, lifecycle, state_history, warning
from .market_model import MarketModel, RULES, TITLES, VERSION, number
from .market_sources import AGES, cboe, load, macro_archive, quote_tail, read_archive, save


def assemble(model,previous,now):
    records=daily_records(model,previous.get('records',[]))
    last=records[-1]
    sessions=calendar().sessions_in_range(records[0]['day'],last['day']).strftime('%Y-%m-%d').tolist()
    if sessions!=[r['day'] for r in records]:
        raise ValueError('SPY 交易日序列不连续，请补全行情后重试')
    if last['day']!=model.labels[-1]:
        raise ValueError('来源最新日期早于本机已冻结的交易日')
    episodes=lifecycle(records)
    state,changes=state_history(records)
    old_episodes={(e['side'],e['day']):e for e in previous.get('dashboard',{}).get('episodes',[])}
    for ep in episodes:
        old=old_episodes.get((ep['side'],ep['day']))
        ep['snapshot']=old['snapshot'] if old else model.details(model.labels.index(ep['day']),ep['side'])
        ep['after']={n:forward(records,ep['end'],n,ep['side']) for n in HORIZONS} if ep['status']=='已确认' else {}
    groups={}
    old=previous.get('dashboard',{})
    for key,title in TITLES.items():
        earned,coverage=last['scores'][key]
        groups[key]=dict(title=title,earned=earned,coverage=coverage,upper=round(earned+100-coverage,2),
                         factors=old['modules'][key]['factors'] if old.get('date')==last['day'] else model.details(-1,key))
    bday=model.breadth_date.iat[-1]
    if pd.isna(bday):
        observed=model.breadth_fields['成分数'].last_valid_index()
        bday=observed.date().isoformat() if observed is not None else None
    b=({key:number(val.loc[pd.Timestamp(bday)]) for key,val in model.breadth_fields.items()}
       if pd.notna(bday) else {})
    macro=[]
    for code,df in model.macro_raw.items():
        r=df.iloc[-1]
        dated=str(r['date']) if pd.notna(r['date']) else None
        macro.append(dict(code=code,date=dated,vintage=r.vintage if pd.notna(r.vintage) else None,
                          provider=r.provider if pd.notna(r.provider) else 'ALFRED',
                          stale=bool(dated and not r.fresh),value=number(r.value)))
    matrix={s:{n:number(df[s].iat[-1]) for n,df in model.performance.items()} for s in model.performance[1].columns}
    bear,bull=(last['scores'][k][0] for k in ('bear','bull'))
    stage=('突破后回踩确认' if last['retests'][1] and bull>=65 else '中期趋势反转' if bull>=65 and last['medium']==1
           else '局部结构反转' if last['parts']['bull'][4]>=20 and last['short']==1 else '短线转强' if bull>=45
           else '初步企稳' if last['short']==1 else '下跌动能衰减' if len(records)>1 and bear<records[-2]['scores']['bear'][0]
           else '短线承压')
    dashboard=dict(version=VERSION,date=last['day'],checked=now.isoformat(),modules=groups,state=state,stage=stage,
                   medium='上行' if last['medium']==1 else '下行' if last['medium']==-1 else '走平',
                   today={s:warning(last,s,RULES['warning']) for s in SIDES},changes=changes,episodes=episodes,
                   breadth=dict(date=str(bday) if pd.notna(bday) else None,values=b,adequate=last['breadth_ok']),
                   cross=matrix,macro=macro,features=last['features'],close=last['price'][3],
                   unavailable=['利率市场预期','企业盈利预期修正','VIX期货曲线'],similar=analogues(records))
    # Once a day's score is published, its raw evidence and stage stay bound to that edition.
    if old.get('date')==last['day']:
        for key in ('cross','macro','breadth','features','stage','medium','similar'):dashboard[key]=old[key]
    return dict(version=VERSION,records=records,dashboard=dashboard,report=backtest(records,episodes))


class TrendFeed:
    def __init__(self,folder,engine):
        self.folder=Path(folder)
        self.engine=engine
        self.lock=Lock()
        self.book=None
        self.busy=False
        self.message=''
        self.retry=0.

    @property
    def path(self):
        return self.folder/(VERSION+'.gz')

    def build(self):
        self.folder.mkdir(parents=True,exist_ok=True)
        end=str(expected_last_close('1D',now_utc()).astimezone(ET).date())
        with httpx.Client(follow_redirects=True,timeout=65) as client:
            try: archive=read_archive(self.folder,client)
            except (httpx.HTTPError,ValueError,OSError):
                archive=load(self.folder/'archive.gz')
                if not archive: raise
            vol=load(self.folder/'vol.gz',{})
            for code in ('VIX','VIX3M'):
                try: vol[code]=cboe(client,code)
                except (httpx.HTTPError,KeyError,ValueError): pass
            save(self.folder/'vol.gz',vol)
            vintages=macro_archive(self.folder,client,end)
        etfs=archive['etfs']
        for s in etfs: etfs[s]={d:r for d,r in etfs[s].items() if d<=end}
        try: quote_tail(etfs,end,self.engine.store.settings()['port'])
        except (RuntimeError,ValueError,OSError): pass
        model=MarketModel(etfs,archive['breadth'],vol,vintages)
        return assemble(model,self.book or {},datetime.now(timezone.utc))

    def update(self):
        try:
            result=self.build()
            save(self.path,result)
            with self.lock: self.book=result
        except Exception as exc:
            with self.lock:self.message=f'刷新未完成：{str(exc)[:200]}'
        finally:
            with self.lock:
                self.busy=False
                self.retry=monotonic()+120

    def read(self,refresh=False):
        end=str(expected_last_close('1D',now_utc()).astimezone(ET).date())
        with self.lock:
            if self.book is None:
                self.book=load(self.path,{})
            if self.book.get('records') and self.book.get('report',{}).get('schema')!=REPORT_VERSION:
                # Upgrade just the evaluation of the frozen signal book, even while offline.
                report=backtest(self.book['records'],self.book['dashboard']['episodes'])
                self.book=dict(self.book,report=report)
            dashboard=self.book.get('dashboard',{})
            if not self.busy and (refresh or (dashboard.get('date')!=end and monotonic()>=self.retry)):
                self.busy=True
                self.message=''
                Thread(target=self.update,daemon=True,name='market-model-refresh').start()
            view={k:v for k,v in dashboard.items() if k not in ('changes','episodes')}
            eps=dashboard.get('episodes',[])
            view.update(episodes=list(reversed(eps[-12:])),last_episode={s:next((e for e in reversed(eps) if e['side']==s),None) for s in SIDES},
                        total_episodes=len(eps),changes=dashboard.get('changes',[])[-10:][::-1],
                        busy=self.busy,error=self.message,expected=end,stale=dashboard.get('date')!=end)
            overall=self.book.get('report',{}).get('groups',{}).get('全部',{})
            view['validation']={s:{k:r[k] for k in ('n','events','hits','valid','miss','lead','timing','recall')} for s,r in overall.items()}
            return view

    def history(self,offset,limit):
        self.read()
        with self.lock:
            es=self.book.get('dashboard',{}).get('episodes',[])[::-1]
            return dict(total=len(es),rows=es[offset:offset+limit])

    def difficulty(self, refresh=False):
        view = self.read(refresh)
        with self.lock:
            records = self.book.get('records', [])
        reading = difficulty_reading(records, now_utc().astimezone(ET).date(), view['expected'])
        return dict(reading, busy=view['busy'], error=view['error'])

    def report(self):
        self.read()
        with self.lock:return self.book.get('report',{})
