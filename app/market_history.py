"""Market state, frozen signal episodes, event study and historical analogues."""
from bisect import bisect_left
from collections import Counter
from math import sqrt
from statistics import mean, median

import numpy as np

from .market_model import RULES, TITLES, VERSION, number
from .market_config import REPLAY_GATES

HORIZONS=(5,10,20,60)
SIDES=('top','bottom')
REPORT_VERSION=2
PERIODS={'互联网泡沫破裂':('2000-03-01','2002-10-31'),'全球金融危机':('2007-10-01','2009-03-31'),
         '欧债危机':('2011-05-01','2011-10-31'),'2015–2016年调整':('2015-05-01','2016-03-31'),
         '加息与缩表':('2018-09-01','2018-12-31'),'疫情流动性危机':('2020-02-01','2020-04-30'),
         '高通胀加息':('2022-01-01','2022-12-31'),'银行业危机':('2023-03-01','2023-05-31')}


def daily_records(model,existing):
    records=list(existing)
    start=bisect_left(model.labels,records[-1]['day'])+1 if records else bisect_left(model.labels,'2000-01-01')
    if records and (start>len(model.days) or model.labels[start-1]!=records[-1]['day']):
        raise ValueError('新行情缺少冻结快照的衔接日')
    scale=records[-1]['price'][3]/model.prices.close.iat[start-1] if records else 1.
    features={k:v.to_numpy() for k,v in model.features.items()}
    scores={k:v.to_numpy(dtype=float) for k,v in model.scores.items()}
    parts={k:[d['p'].to_numpy(dtype=float) for d in v] for k,v in model.dims.items()}
    for i in range(start,len(model.days)):
        p=model.prices.iloc[i]
        score={k:[number(x) for x in vals[i]] for k,vals in scores.items()}
        factors={k:[number(a[i]) for a in v] for k,v in parts.items()}
        records.append(dict(day=model.labels[i],price=[number(p[k]*scale) for k in ('open','high','low','close')],
                  ref=[number(p.reference_top*scale),number(p.reference_bottom*scale)],scores=score,parts=factors,
                  features={k:number(v[i]) for k,v in features.items()},draw=number(p.draw),rally=number(p.rally),
                  break_low=bool(p.break_low),break_high=bool(p.break_high),short=number(p.short),medium=number(p.medium),
                  breadth_ok=bool(model.dims['bottom'][2]['c'].iat[i]>=18),
                  retests=[bool(model.retests[k].iat[i]) for k in ('bear','bull')]))
    return records


def warning(r,side,threshold):
    score,coverage=r['scores'][side]
    f=r['parts'][side]
    ready=coverage>=RULES['min_warning_coverage'] and r['breadth_ok']
    if side=='top':
        evidence=(r['rally'] or 0)>=RULES['prior_rally'] and max(f[1],f[2],f[3])>=5
    else:
        evidence=(r['draw'] or 0)<=-RULES['prior_drop'] and (f[1]>=7 or f[2]>=9)
    return ready and evidence and score>=threshold


def confirmation(r,side):
    score,coverage=r['scores']['bear' if side=='top' else 'bull']
    return score>=RULES['confirmation'] and coverage>=RULES['min_trend_coverage']


def regime(r,prior):
    top,bottom=(warning(r,s,RULES['warning']) for s in SIDES)
    bear,bull=(confirmation(r,s) for s in SIDES)
    if not r['breadth_ok'] or min(r['scores'][s][1] for s in SIDES)<RULES['min_warning_coverage']:
        return '证据不足','市场广度或跨市场证据覆盖不足'
    if bottom and bear: return '抛售衰竭','底部证据达标，下跌趋势仍在'
    if bottom: return '底部构筑','低位承接或市场广度修复达标'
    if top: return '顶部构筑','前期上涨后出现多组走弱证据'
    if r['parts']['bottom'][0]>=10 and bear: return '恐慌性抛售','恐慌维度达到10/15且下跌确认'
    if bear:return ('持续下跌' if prior in ('下跌趋势形成','持续下跌','恐慌性抛售','抛售衰竭') else '下跌趋势形成'),'下跌确认达到门槛'
    if bull and (r['medium'] or 0)<=0: return '初步趋势反转','短线已转强，中期均线仍未上行'
    if bull and r['retests'][1]: return '上涨趋势确认','已突破的局部高点获得回踩确认'
    if r['parts']['top'][0]>=7: return '上涨过热','上涨偏离维度达到7/10'
    if bull:return '健康上涨','上涨趋势达标且中期均线上行'
    if r['short']==1 and (r['medium'] or 0)<=0:return '短期反弹','收复短期均线，中期方向仍弱'
    return '过渡整理','当前没有占优的趋势或顶底组合'


def lifecycle(records,threshold=None):
    threshold=RULES['warning'] if threshold is None else threshold
    episodes=[]
    opened={}
    previous={s:False for s in SIDES}
    for i,r in enumerate(records):
        o,h,l,c=r['price']
        for j,side in enumerate(SIDES):
            up=side=='bottom'
            hit=warning(r,side,threshold)
            ep=opened.get(side)
            if ep:
                sign=1 if up else -1
                favorable=sign*((h if up else l)/ep['price']-1)*100
                adverse=sign*((l if up else h)/ep['price']-1)*100
                ep.update(mfe=max(ep['mfe'],favorable),mae=min(ep['mae'],adverse),
                          peak=max(r['scores'][side][0],ep['peak']),duration=i-ep['i'])
                broken=c<ep['reference'] if up else c>ep['reference']
                status='失效' if broken else '已确认' if confirmation(r,side) else '到期' if ep['duration']>=RULES['watch_days'] else None
                if status:
                    ep.update(status=status,resolved=r['day'],resolved_price=c,end=i)
                    del opened[side]
            if hit and not previous[side] and side not in opened:
                confirmed=confirmation(r,side)
                ep=dict(side=side,i=i,day=r['day'],price=c,score=r['scores'][side][0],peak=r['scores'][side][0],
                        reference=r['ref'][j],duration=0,mfe=0.,mae=0.,status='已确认' if confirmed else '观察中',
                        resolved=r['day'] if confirmed else None,resolved_price=c if confirmed else None,end=i if confirmed else None)
                episodes.append(ep)
                if not confirmed: opened[side]=ep
            previous[side]=hit
    return episodes


def state_history(records):
    current='证据不足'
    pending=None
    count=0
    changes=[]
    for r in records:
        target,reason=regime(r,current)
        count=count+1 if pending==target else 1
        pending=target
        invalid=(r['break_low'] and current in ('底部构筑','健康上涨','上涨趋势确认','初步趋势反转','短期反弹')
                 or r['break_high'] and current in ('顶部构筑','下跌趋势形成','持续下跌'))
        if target!=current and (target=='证据不足' or count>=RULES['persistence'] or invalid):
            changes.append(dict(day=r['day'],before=current,after=target,reason=reason+
                                ('；局部结构失效' if invalid else '；连续两日满足' if count>=2 else ''),
                                scores={k:v[0] for k,v in r['scores'].items()}))
            current=target
    return current,changes


def forward(records,i,n,side='bottom'):
    if i+n>=len(records): return None
    path=[r['price'] for r in records[i+1:i+n+1]]
    entry=path[0][0]
    sign=1 if side=='bottom' else -1
    peak=1
    dd=0
    for _,_,_,c in path:
        equity=1+sign*(c/entry-1)
        peak=max(peak,equity)
        dd=min(dd,equity/peak-1)
    return dict(ret=100*sign*(path[-1][3]/entry-1),dd=100*dd,
                mfe=max([0]+[100*sign*(p[1 if sign==1 else 2]/entry-1) for p in path]),
                mae=min([0]+[100*sign*(p[2 if sign==1 else 1]/entry-1) for p in path]))


def extrema(records,side):
    s=1 if side=='bottom' else -1
    prices=np.array([r['price'][3]*s for r in records])
    raw=np.array([r['price'][3] for r in records])
    accepted=[]
    radius=RULES['event_radius']
    for i in range(20,len(prices)-20):
        if prices[i]!=min(prices[i-radius:i+radius+1]):continue
        if min(max(prices[i-20:i])-prices[i],max(prices[i+1:i+21])-prices[i])<RULES['event_move']*raw[i]:continue
        if accepted and i-accepted[-1]<=radius:
            if prices[i]<prices[accepted[-1]]: accepted[-1]=i
        else: accepted.append(i)
    return accepted


def match(signals,targets):
    # One signal and one labelled event per match, ordered by first alert.
    remaining=set(targets)
    pairs=[]
    for e in signals:
        near=[t for t in remaining if abs(t-e['i'])<=RULES['match_days']]
        if near:
            t=min(near,key=lambda t:(abs(t-e['i']),t))
            remaining.remove(t)
            pairs.append((t,e))
    return pairs


def price_crossings(records):
    """Reference only: cross the mean of the preceding 20 completed closes."""
    prices=[r['price'][3] for r in records]
    signals={s:[] for s in SIDES}
    previous=0
    for i in range(20,len(prices)):
        gap=prices[i]-mean(prices[i-20:i])
        direction=1 if gap>0 else -1 if gap<0 else 0
        if direction and previous and direction!=previous:
            side='bottom' if direction>0 else 'top'
            signals[side].append(dict(i=i,side=side,status='均线交叉'))
        if direction: previous=direction
    return signals


def stats(records,signals,targets,eligible):
    signals=[e for e in signals if eligible(e['i'])]
    targets=[i for i in targets if eligible(i)]
    pairs=match(signals,targets)
    n=len(signals); hits=len(pairs)
    leads=[t-e['i'] for t,e in pairs]
    timing=dict(early=sum(d>0 for d in leads),same=leads.count(0),late=sum(d<0 for d in leads),unmatched=n-hits)
    lag=[e['end']-t for t,e in pairs if e['status']=='已确认']
    outcomes={}
    for h in HORIZONS:
        values=[v for e in signals if (v:=forward(records,e['i'],h,e['side']))]
        if values:
            returns=[v['ret'] for v in values]
            outcomes[h]=dict(n=len(values),win=100*sum(x>0 for x in returns)/len(values),avg=mean(returns),
                             q25=float(np.percentile(returns,25)),median=median(returns),q75=float(np.percentile(returns,75)),
                             mae=median(v['mae'] for v in values),mfe=median(v['mfe'] for v in values),dd=min(v['dd'] for v in values))
    interval=None
    if n:
        frac=hits/n
        center=(frac+1.96**2/(2*n))/(1+1.96**2/n)
        margin=1.96*sqrt(frac*(1-frac)/n+1.96**2/(4*n*n))/(1+1.96**2/n)
        interval=[max(0,center-margin),min(1,center+margin)]
    return dict(n=n,events=len(targets),hits=hits,valid=hits/n if n else None,interval=interval,false=(n-hits)/n if n else None,
                timing=timing,recall=hits/len(targets) if targets else None,
                miss=1-hits/len(targets) if targets else None,lead=mean(leads) if leads else None,
                delay=mean(lag) if lag else None,outcomes=outcomes,status=dict(Counter(e['status'] for e in signals)))


def backtest(records,episodes):
    days=[r['day'] for r in records]
    last=len(days)-21
    targets={s:extrema(records,s) for s in SIDES}
    prices=np.array([r['price'][3] for r in records])
    correction=set()
    bear_rally=set()
    peak=0
    for i,p in enumerate(prices):
        if i>=63 and p/prices[max(0,i-251):i+1].max()<.85 and records[i]['break_low']:
            recent=prices[i-20:i]
            rebound=max(recent/np.minimum.accumulate(recent)-1)
            if rebound>=.05:bear_rally.update(range(max(i-10,0),i+1))
        if p<prices[peak]:continue
        if peak>=200 and .10<=1-prices[peak:i+1].min()/prices[peak]<=.15 and prices[peak]>prices[peak-199:peak+1].mean():
            correction.update(j for j in range(peak,i) if prices[j]<=prices[peak]*.95)
        peak=i
    groups={'全部':lambda i:True,**{name:(lambda i,a=a,b=b:a<=days[i]<=b) for name,(a,b) in PERIODS.items()},
            '普通牛市回调':lambda i:i in correction,'熊市反弹后再跌':lambda i:i in bear_rally}
    results={name:{s:stats(records,[e for e in episodes if e['side']==s],targets[s],lambda i:f(i) and 20<=i<=last)
                   for s in SIDES} for name,f in groups.items()}
    # Expanding past labels to choose a threshold; purge 60 sessions before each test fold.
    candidates=set().union(*REPLAY_GATES.values())
    alternatives={v:(episodes if v==RULES['warning'] else lifecycle(records,v)) for v in candidates}
    crosses=price_crossings(records)
    folds=[]
    for year in range(int(days[0][:4])+5,int(days[-1][:4])+1):
        lo=bisect_left(days,str(year))
        hi=min(last,bisect_left(days,str(year+1))-1)
        if hi<lo:continue
        for side in SIDES:
            training_end=lo-60
            train=extrema(records[:training_end],side)
            def fit(v):
                es=[e for e in alternatives[v] if e['side']==side and 20<=e['i']<training_end-20]
                return 2*len(match(es,train))/max(1,len(train)+len(es))
            gate=max(REPLAY_GATES[side],key=lambda v:(fit(v),-abs(v-RULES['warning'])))
            rows=[e for e in alternatives[gate] if e['side']==side]
            eligible=lambda i:lo<=i<=hi
            result=stats(records,rows,targets[side],eligible)
            baseline=result if gate==RULES['warning'] else stats(records,[e for e in episodes if e['side']==side],targets[side],eligible)
            price_only=stats(records,crosses[side],targets[side],eligible)
            summary_keys=('n','events','hits','timing')
            folds.append(dict(year=year,side=side,gate=gate,**result,
                              baseline={k:baseline[k] for k in summary_keys},price_only={k:price_only[k] for k in summary_keys}))
    ablations=[]
    for side,name,idx in [('top','等权相对强弱',3),('top','波动异常',4),('top','信用恶化',5),
                          ('bottom','广度改善',2),('bottom','波动修复',3),('bottom','信用稳定',4)]:
        altered=[]
        for r in records:
            parts=list(r['parts'][side])
            drop=parts[idx]
            parts[idx]=0
            earned,coverage=r['scores'][side]
            altered.append(dict(r,parts={**r['parts'],side:parts},scores={**r['scores'],side:[earned-drop,coverage]}))
        es=[e for e in lifecycle(altered) if e['side']==side]
        ablations.append(dict(side=side,removed=name,**stats(records,es,targets[side],lambda i:20<=i<=last)))
    return dict(schema=REPORT_VERSION,groups=results,folds=folds,ablations=ablations,dates=[days[0],days[-1]],rule=(
        '收盘价为左右各10日的局部极值，前后20日各有至少5%的反向距离。相距不超过10个交易日的同侧极值合并。'
        '按预警先后，在同一统计区间内选最近的未配对极值，最多相距10个交易日。末尾20日等待标签成熟。'
        '早于极值、同日、晚于极值都计入配对。配对率以预警数为分母，事件覆盖率以已标注极值数为分母。'
        '提前天数为极值日减预警日。确认延迟为确认日减极值日。收益为次日开盘至第N日收盘的方向性变动，顶部下跌为正。'))


def analogues(records, *, history_end=None):
    last=records[-1]
    keys=list(last['features'])
    x=np.array([[r['features'].get(k) for k in keys] for r in records],dtype=float)
    cutoff=len(records)-1-max(HORIZONS)
    if history_end is not None:
        # The entire forward window must fall before the held-out episode.
        cutoff=min(cutoff,history_end-max(HORIZONS))
    if cutoff<252:return []
    # Fit only to eligible, fully matured historical observations.
    pool=x[:cutoff+1]
    scale=np.array([np.std(col[np.isfinite(col)]) if np.isfinite(col).sum()>=60 else np.nan for col in pool.T])
    available=np.isfinite(x[-1]) & (scale>1e-9)
    if available.sum()<6:return []
    delta=(pool-x[-1])/np.where(scale>1e-9,scale,np.nan)
    weights=np.array([1.5 if '广度' in k or '利差' in k else 1 for k in keys])
    valid=np.isfinite(delta)&available
    coverage=(valid*weights).sum(axis=1)/(available*weights).sum()
    distance=np.sqrt(np.nansum(np.where(valid,delta**2*weights,np.nan),axis=1)/np.maximum((valid*weights).sum(axis=1),1))/np.maximum(coverage,.01)
    chosen=[]
    result=[]
    for i in np.argsort(distance):
        if coverage[i]<RULES['analog_min_features'] or any(abs(i-j)<RULES['spacing'] for j in chosen): continue
        chosen.append(int(i))
        inds=sorted(np.flatnonzero(valid[i]),key=lambda j:abs(delta[i,j]))
        def describe(j):return dict(name=keys[j],then=number(x[i,j]),now=number(x[-1,j]))
        result.append(dict(day=records[i]['day'],similarity=round(100/(1+distance[i]),1),coverage=number(coverage[i]),
                           alike=[describe(j) for j in inds[:2]],different=[describe(j) for j in inds[-2:][::-1]],
                           macro=records[i]['scores']['macro'],outcomes={n:forward(records,i,n) for n in HORIZONS}))
        if len(result)>=RULES['neighbors']: break
    return result
