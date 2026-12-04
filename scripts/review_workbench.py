"""Reproduce the November workbench audit from saved public market data."""
import gzip
import hashlib
import json
import sqlite3
import sys
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from random import Random
from datetime import timedelta
from pathlib import Path
from statistics import mean, median, stdev
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from xml.etree import ElementTree as XML

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.analysis import analyze_closed
from app.backtest import build_signals, simulate, summary
from app.entry_score import entry_score
from app.market import bar_end
from app.market_history import PERIODS, analogues, forward, lifecycle
from app.market_studies import divergence, long_term, minute_series
from app.store import SYMBOLS, Store
from app.study_journal import StudyJournal, observations_at
from scripts import validate_bottom_scenarios as scenarios

DATA = ROOT/'data'
WINDOWS=[('2025-05-29','2025-11-28'),('2025-11-29','2026-05-28'),('2026-05-29','2026-11-25')]


def load(path):
    with (gzip.open(path,'rt',encoding='utf8') if path.suffix=='.gz' else path.open(encoding='utf-8-sig')) as stream:
        return json.load(stream)


def buckets(samples):
    controls=defaultdict(list)
    for key,group,result,mae in samples:
        controls[key].append(result)
    groups=defaultdict(list)
    for key,group,result,mae in samples:
        groups[group].append((result,mae,mean(controls[key])))
    return {group:dict(n=len(items),net=mean(x[0] for x in items),win=100*mean(x[0]>0 for x in items),
                       worst_mae=min(x[1] for x in items),control=mean(x[2] for x in items))
            for group,items in sorted(groups.items())}


def held_out(samples):
    # Evaluate the last cached half-year separately. The matching set excludes the high-score group.
    held=[row for row in samples if row[0][1]>='2026-06']
    ordinary=defaultdict(list)
    for key,band,ret,_ in held:
        if band=='<60':ordinary[key].append(ret)
    grouped=defaultdict(list)
    excluded=0
    for key,band,ret,_ in held:
        if band not in ('80–99','100'):continue
        if not ordinary[key]:
            excluded+=1
            continue
        grouped[key[1]].append(ret-mean(ordinary[key]))
    # Keep all symbols from a calendar month together. Include months with no signals.
    months=sorted({k[1] for k,*_ in held})
    rng=Random(20261127)
    draws=[]
    for _ in range(4000):
        sample=[v for month in rng.choices(months,k=len(months)) for v in grouped.get(month,())]
        if sample:draws.append(mean(sample))
    values=[v for sample in grouped.values() for v in sample]
    draws.sort()
    return dict(n=len(values),months=len(months),active_months=len(grouped),excluded=excluded,
                empty_months=[m for m in months if m not in grouped],empty_draws=4000-len(draws),
                excess=mean(values) if values else None,
                interval=[draws[int(p*(len(draws)-1))] for p in (.025,.975)] if len(grouped)>=3 else None)


def scores():
    samples=defaultdict(list)
    shapes=Counter()
    excluded=Counter()
    for symbol in SYMBOLS:
        for start,end in WINDOWS:
            key=json.dumps([symbol,start,end,'2026-11-26','QFQ-RTH-start-v2'])
            frames=load(DATA/'backtests'/(hashlib.sha256(key.encode()).hexdigest()+'.json.gz'))
            daily,hour,bars=[frames[k] for k in ('1D','60m','15m')]
            closes={tf:[bar_end(b,tf) for b in frames[tf]] for tf in ('1D','60m')}
            for i,b in enumerate(bars):
                day=b['time'][:10]
                if b['time'][11:16]!='12:45' or not start<=day<=end: continue
                if i+26>=len(bars) or bars[i+26]['time'][:10]>end:
                    excluded['未满26根']+=1
                    continue
                close=bar_end(b,'15m')
                d,h=[bisect_right(closes[k],close) for k in ('1D','60m')]
                analysis=analyze_closed({'1D':daily[max(0,d-220):d],'60m':hour[max(0,h-80):h],
                                         '15m':bars[max(0,i-60):i+1]},now=close+timedelta(seconds=3))
                if not analysis['fresh'] or not analysis['ready']:
                    excluded['资料不足']+=1
                    continue
                entry=bars[i+1]['open']*1.0005*1.00025
                net=100*(bars[i+26]['close']*.9995*.99975/entry-1)
                mae=min(0,100*(min(r['low'] for r in bars[i+1:i+27])/entry-1))
                for setup in entry_score({'analysis':analysis},{'mode':'replay'})['setups']:
                    n=setup['total']
                    band='<60' if n<60 else '60–79' if n<80 else '80–99' if n<100 else '100'
                    samples[setup['name']].append(((symbol,day[:7]),band,net,mae))
            for tf in ('1D','60m','15m'):
                rows=frames[tf]
                for i in range(max(0,len(rows)-40),len(rows)):
                    seen=observations_at(rows[:i+1],i,tf)
                    shapes['bar_checks']+=1
                    shapes['active_cards']+=len(seen)
                    shapes['mismatches']+=int(seen!=observations_at(rows,i,tf))
    return dict(bands={k:buckets(v) for k,v in samples.items()},held={k:held_out(v) for k,v in samples.items()},
                excluded=excluded,shapes=shapes)


def stocks():
    samples=[]
    for symbol in SYMBOLS:
        bars=scenarios.read(symbol)
        for i in range(219,len(bars)-60,5):
            state=long_term(bars[i-219:i+1])['timing']['status']
            ret,mae,_=scenarios.forward(bars,i,60)
            samples.append(((symbol,bars[i]['time'][:7]),state,100*((1+ret)*.9995*.99975/(1.0005*1.00025)-1),mae*100))
    groups=defaultdict(list)
    events,_=scenarios.validate()
    for s in SYMBOLS:
        bars=scenarios.read(s)
        for e in events:
            if e['symbol']!=s or e['variant']!='现版' or not e['returns'][20]: continue
            i=e['i']
            vol=stdev(bars[j]['close']/bars[j-1]['close']-1 for j in range(i-19,i+1))*100
            groups[(scenarios.PEERS[s],'<2%' if vol<2 else '≥2%')].append(e['returns'][20][0]*100)
            for g in e['groups']:
                groups[(g,'全部')].append(e['returns'][20][0]*100)
    tops=defaultdict(list)
    confirmations=scenarios.read('events')
    for symbol in SYMBOLS:
        bars=scenarios.read(symbol)
        index={b['time'][:10]:i for i,b in enumerate(bars)}
        for e in confirmations:
            if e['model']!='个股见顶' or e['symbol']!=symbol or not e['horizons']['20']:continue
            i=index[e['day']]
            vol=stdev(bars[j]['close']/bars[j-1]['close']-1 for j in range(i-19,i+1))*100
            tops[scenarios.PEERS[symbol]+(' / <2%' if vol<2 else ' / ≥2%')].append(e['horizons']['20']['ret'])
    return dict(timing=buckets(samples),bottom={k+' / '+v:[len(r),mean(r)] for (k,v),r in groups.items()},
                top={k:[len(r),mean(r)] for k,r in tops.items()})


def journal():
    results={}
    start,end=WINDOWS[-1]
    with TemporaryDirectory() as folder:
        stores=[Store(Path(folder)/f'{i}.db') for i in (0,1)]
        try:
            for s in ('AAPL','MSFT'):
                key=json.dumps([s,start,end,'2026-11-26','QFQ-RTH-start-v2'])
                frames=load(DATA/'backtests'/(hashlib.sha256(key.encode()).hexdigest()+'.json.gz'))
                for tf,rows in frames.items():
                    rows=rows[-260:]
                    n=len(rows)-40
                    for j,store in enumerate(stores):
                        worker=StudyJournal(SimpleNamespace(store=store),None)
                        worker.scan(s,tf,rows[:n],bar_end(rows[n-1],tf))
                        for k in (range(n+1,len(rows)+1) if j==0 else [len(rows)]):
                            worker.scan(s,tf,rows[:k],bar_end(rows[k-1],tf))
                    sql='SELECT kind,episode,bar_time,confirmed,price,evidence FROM study_observations WHERE symbol=? AND tf=? AND bar_time>?'
                    ledgers=[set(tuple(r) for r in store.db.execute(sql,(s,tf,rows[n-1]['time']))) for store in stores]
                    results[s+' '+tf]=[len(ledgers[0]),len(ledgers[1]),len(ledgers[0]^ledgers[1])]
        finally:
            for store in stores:store.db.close()
    return results


def market():
    import pandas as pd
    model=load(DATA/'market-trend/market-2.0.0.gz')
    records=model['records']
    days=[r['day'] for r in records]
    episodes=lifecycle(records)
    crises=[]
    for name,lo,hi in scenarios.WINDOWS:
        start=bisect_left(days,lo)
        hit=next((e for e in episodes if e['side']=='bottom' and lo<=e['day']<=hi),None)
        # A missing alarm stays a miss. Separately audit the similarity tool at a fixed drawdown anchor.
        i=hit['i'] if hit else next((j for j in range(start,bisect_right(days,hi)) if (records[j]['draw'] or 0)<=-.10),None)
        if i is None:
            crises.append(dict(name=name,day=None,alarm=False))
            continue
        similar=analogues(records[:i+1],history_end=start-1)
        depth=records[i]['draw']
        controls=[]
        for j in sorted(range(start-60),key=lambda j:abs((records[j]['draw'] or 0)-depth)):
            if abs((records[j]['draw'] or 0)-depth)>.02: break
            if any(days[j]<=b and days[j+60]>=a for a,b in PERIODS.values()): continue
            if all(abs(j-k)>=60 for k in controls): controls.append(j)
            if len(controls)==5:break
        crises.append(dict(name=name,day=days[i],alarm=bool(hit),actual=forward(records,i,20)['ret'],
                           similar=[(a['day'],a['outcomes'][20]['ret']) for a in similar],
                           control=[(days[j],forward(records,j,20)['ret']) for j in controls]))
    coverage=defaultdict(list)
    for row in records:coverage[row['day'][:4]].append(row['scores']['macro'][1])
    cols=['top','bear','bottom','bull']
    complete=[{k:r['scores'][k][0] for k in cols} for r in records if all(r['scores'][k][1]==100 for k in cols)]
    corr=pd.DataFrame(complete).rank().corr()
    with sqlite3.connect('file:data/trenddesk.db?mode=ro',uri=True) as db:
        hist=json.loads(db.execute("SELECT value FROM kv WHERE key='macro_public_v1'").fetchone()[0])['values']['AIBI']['data']['history']
    return dict(crises=crises,coverage={y:round(mean(v),1) for y,v in coverage.items()},
                complete_days=len(complete),correlations={k+' / '+c:round(corr.loc[k,c],3) for i,k in enumerate(cols) for c in cols[i+1:]},
                bubble=dict(n=len(hist),start=hist[0]['date'],end=hist[-1]['date'],range=[min(p['value'] for p in hist),max(p['value'] for p in hist)],high70=sum(p['value']>=70 for p in hist)),
                ablations=model['report']['ablations'])


def liquidity():
    frames={tf:load(DATA/f'review-DGRS-{tf}.json') for tf in ('1D','60m','15m')}
    start,end=WINDOWS[-1]
    signals,n=build_signals(frames,start,end,{})
    bars=[b for b in frames['15m'] if start<=b['time'][:10]<=end]
    result={}
    for kind in ('breakout','pullback'):
        for slip in (5,25,50):
            for cap in (None,.01):
                params=dict(fee_bps=2.5,slippage_bps=slip,risk_percent=1,target_r=2,max_bars=130)
                run=simulate('DGRS',bars,signals[kind],params,100000,max_volume_share=cap)
                m=summary(run['trades'],run['curve'],100000)
                result[str((kind,slip,cap))]=[m['trades'],m['return_pct'],m['max_drawdown_pct'],run['size_caps'],sum(t['reason']=='gap_stop' for t in run['trades'])]
    return dict(evaluated=n,median_volume=median(b['volume'] for b in bars),stress=result)


def minutes():
    result={}
    for symbol in ('SPY','DGRS'):
        bars=load(DATA/f'review-{symbol}-1m.json')
        day=bars[-1]['time'][:10]
        off=next(i for i,b in enumerate(bars) if b['time'][:10]==day)
        rows=minute_series(bars)[off:]
        gaps=sum((b['time']!=a['time'] and bar_end(a,'1m')!=bar_end(b,'1m')-timedelta(minutes=1)) for a,b in zip(rows,rows[1:]))
        zero=sum(b['volume']==0 for b in rows)
        def first(rows,key):
            return next((r['time'][11:16] for i,r in enumerate(rows) if divergence(rows[:i+1],key).get('anchor')),None)
        initial={k:first(rows,k) for k in ('dif','rsi')}
        # Remove a minute immediately before first confirmation to challenge right-side pivot validation.
        target=next((t for t in initial.values() if t),None)
        omit=max(1,next((i-1 for i,r in enumerate(rows) if r['time'][11:16]==target),len(rows)//2))
        cut=minute_series(bars[:off+omit]+bars[off+omit+1:])[off:]
        result[symbol]=dict(day=day,n=len(rows),gaps=gaps,zero=zero,first=initial,removed=rows[omit]['time'][11:16],
                            after={k:first(cut,k) for k in initial},vwap_suppressed=cut[-1]['vwap'] is None)
    file=DATA/'review-natural-gaps.json'
    if file.exists():
        rows=[r for r in minute_series(load(file)) if r['time'].startswith('2026-11-16')]
        result['DGRS自然缺线']=dict(n=len(rows),start=rows[0]['time'],vwap_suppressed=all(r['vwap'] is None for r in rows),
                              first={k:first(rows,k) for k in ('dif','rsi')})
    return result


def bubble():
    import httpx
    archive=DATA/'market-trend'
    qqq=load(archive/'archive.gz')['etfs']['QQQ']
    tail=load(archive/'tail.gz')
    qqq.update(tail.get('QQQ',{}))
    days=sorted(qqq)
    # Select quarter ends before looking at index values. Also audit every item in the current feed.
    dates={d[:7]:d for d in days if '2019'<=d<='2026-11-25' and d[5:7] in ('03','06','09','12')}
    cache=DATA/'review-bubble-public.json'
    if cache.exists(): data=load(cache)
    else:
        with httpx.Client(timeout=12,follow_redirects=True) as client:
            feed=client.get('https://aibubblemonitor.com/api/v2/feed')
            feed.raise_for_status()
            published={i.findtext('link').rsplit('/',1)[-1]:i.findtext('pubDate') for i in XML.fromstring(feed.content).findall('./channel/item')}
            data={}
            for d in sorted(set(dates.values())|set(published)):
                try:
                    res=client.get('https://aibubblemonitor.com/api/v2/day/'+d)
                    res.raise_for_status()
                    p=res.json()
                    if p['date']!=d or p['seriesId']!='aibi-2.0': raise ValueError('日期或版本不符')
                    data[d]=dict(value=p['headline']['value'],band=p['headline']['band'],reconstructed=p.get('reconstructed'),
                                 pub=published.get(d))
                except (httpx.HTTPError,KeyError,ValueError) as e: data[d]=dict(error=type(e).__name__)
        cache.write_text(json.dumps(data),encoding='utf8')
    groups=defaultdict(list)
    for d in dates.values():
        p=data.get(d,{})
        i=bisect_left(days,d)
        if 'band' not in p or i+20>=len(days):continue
        path=[qqq[t] for t in days[i+1:i+21]]
        peak=path[0][0]
        dd=0
        for b in path:
            peak=max(peak,b[3])
            dd=min(dd,100*(b[3]/peak-1))
        groups[p['band']].append(dd)
    from email.utils import parsedate_to_datetime
    from app.market import bounds
    live={}
    for n in (5,20,60):
        groups_live=defaultdict(list)
        for d,p in data.items():
            if not p.get('pub') or p.get('reconstructed') is not False:continue
            publication=parsedate_to_datetime(p['pub'])
            j=bisect_right(days,d)
            if j+n>len(days) or publication>=bounds(days[j])[0]:continue
            peak=qqq[days[j]][0]
            dd=0
            for t in days[j:j+n]:
                peak=max(peak,qqq[t][3])
                dd=min(dd,100*(qqq[t][3]/peak-1))
            groups_live[p['band']].append(dd)
        live[n]={k:[len(v),median(v)] for k,v in groups_live.items()}
    return dict(requested=len(data),missing=sum('error' in p for p in data.values()),
                reconstructed=sum(p.get('reconstructed') is True for p in data.values()),
                feed_publications=sum(bool(p.get('pub')) for p in data.values()),quarters=len(dates),
                published=live,drawdowns={k:[len(v),median(v),min(v)] for k,v in groups.items()})


if __name__=='__main__':
    for name in sys.argv[1:] or ('scores','stocks','market','liquidity','minutes'):
        result={'scores':scores,'stocks':stocks,'market':market,'liquidity':liquidity,'minutes':minutes,'bubble':bubble,'journal':journal}[name]()
        path=DATA/f'review-audit-{name}.json'
        path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        print(path.name,flush=True)
