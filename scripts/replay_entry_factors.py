"""Full-session historical entry checklist audit. Uses the frozen 2026-11-26 moomoo archive."""
from collections import Counter, defaultdict, deque
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.backtest import STRATEGIES, build_signals, expected_times, simulate, summary, validate_coverage
from app.store import SYMBOLS
from scripts.review_workbench import WINDOWS, DATA, load

KINDS=('breakout','pullback')
BASE='原规则'
VOLUME_CONTROL='同覆盖原量比'
SLOT_VOLUME='同一时刻量比'
PARAMS=dict(capital=100000,risk_percent=1,target_r=2,max_bars=130,fee_bps=2.5,slippage_bps=5)
SLEEVE=PARAMS['capital']/len(SYMBOLS)


def collect(symbol,start,end):
    digest=sha256(json.dumps([symbol,start,end,'2026-11-26','QFQ-RTH-start-v2']).encode()).hexdigest()
    frames=load(DATA/'backtests'/(digest+'.json.gz'))
    validate_coverage(frames,start,end)
    variants=defaultdict(dict)
    previous={}
    features={}
    checks=defaultdict(Counter)
    volumes=defaultdict(lambda: deque(maxlen=20))
    comparable_bars=0
    def observe(bar,result):
        nonlocal comparable_bars
        stamp=bar['time']
        inside=start<=stamp[:10]<=end
        past=volumes[stamp[11:16]]
        slot_ratio=bar['volume']/mean(past) if len(past)==20 and sum(past)>0 else None
        past.append(bar['volume'])
        if not (result['ready'] and result['fresh']):
            previous.clear()
            return
        signals={s['kind'] for s in result['signals']}
        comparable_bars+=int(inside and slot_ratio is not None)
        for kind in KINDS:
            rows=[r for r in result['conditions'] if r['group'] in ('共同条件','入场量能',STRATEGIES[kind])]
            failed=[r['label'] for r in rows if not r['met']]
            assert (not failed)==(kind in signals)
            if inside:
                for r in rows:checks[kind][r['label']]+=int(not r['met'])
                if not failed:
                    features[kind,stamp]=result['volume_ratio']
            experiments=[(row['label'],not failed or failed==[row['label']]) for row in rows]
            nonvolume_ok=all(r['met'] for r in rows if r['group']!='入场量能')
            experiments.extend([(VOLUME_CONTROL,slot_ratio is not None and not failed),
                                (SLOT_VOLUME,slot_ratio is not None and slot_ratio>=1.5 and nonvolume_ok)])
            for label,hit in experiments:
                key=(kind,label)
                output=variants[key]
                if hit and not previous.get(key) and inside:
                    output[stamp]=dict(stop=result['stop'],signal_time=result['bar_close_time'],
                                       signal_price=bar['close'],detail=label,miss=bool(failed))
                previous[key]=hit
    baseline,n=build_signals(frames,start,end,dict(volume_multiple=1.5,near_percent=.5),on_close=observe)
    for kind in KINDS:variants[kind,BASE]=baseline[kind]
    bars=[b for b in frames['15m'] if start<=b['time'][:10]<=end]
    assert n==len(bars) and [b['time'] for b in bars]==expected_times(start,end)
    return bars,variants,features,checks,comparable_bars


def bucket(stamp):
    t=stamp[11:16]
    return '09:45–10:30' if t<='10:30' else '10:45–14:45' if t<'15:00' else '15:00–16:00'


def run():
    periods=[]
    events=[]
    sensitivity=defaultdict(list)
    matched=defaultdict(list)
    count=0
    comparable=0
    volume_experiment=[]
    for block,(start,end) in enumerate(WINDOWS,1):
        portfolios={}
        controls=defaultdict(list)
        near=defaultdict(list)
        fail_counts=Counter()
        for s in SYMBOLS:
            bars,variants,features,checks,comparable_bars=collect(s,start,end)
            count+=len(bars)
            comparable+=comparable_bars
            index={b['time']:i for i,b in enumerate(bars)}
            for kind,counts in checks.items():
                for label,v in counts.items():fail_counts[kind,label]+=v
            for (kind,label),signals in variants.items():
                baseline=variants[kind,BASE]
                sim=simulate(s,bars,signals,PARAMS,SLEEVE)
                signal_n=len(signals)
                assert signal_n==len(sim['trades'])+sum(sim['skipped'].values())
                key=(kind,label)
                if key not in portfolios:
                    portfolios[key]=dict(equity=[0.]*len(bars),trades=[],signals=0,skip=Counter(),added=0,lost=0)
                port=portfolios[key]
                for i,p in enumerate(sim['curve']):port['equity'][i]+=p['equity']
                port['trades'].extend(sim['trades'])
                port['signals']+=signal_n
                port['skip'].update(sim['skipped'])
                port['added']+=len(signals.keys()-baseline.keys())
                port['lost']+=len(baseline.keys()-signals.keys())
                trades={t['signal_time']:t for t in sim['trades']}
                for stamp,signal in signals.items():
                    i=index[stamp]
                    clk=signal['signal_time']
                    # Compare the same stock, month and exact 15-minute closing time.
                    match=(s,stamp[:7],clk[11:16])
                    ret=None
                    if i+26<len(bars):
                        fee=PARAMS['fee_bps']/10000
                        slip=PARAMS['slippage_bps']/10000
                        ret=100*(bars[i+26]['close']*(1-slip)*(1-fee)/(bars[i+1]['open']*(1+slip)*(1+fee))-1)
                    if label!=BASE:
                        if signal['miss']:
                            near[key].append((match,ret))
                        continue
                    if ret is not None:controls[kind,match].append(ret)
                    t=trades.get(clk)
                    if t:
                        status='成交'
                    elif any(p['entry_time']<=stamp<p['exit_bar_time'] for p in sim['trades']):
                        status='已有持仓'
                    elif i==len(bars)-1:status='区间结束'
                    elif bars[i+1]['open']*1.0005<=signal['stop'] or signal['stop']<=0:status='保护位无效'
                    else:raise AssertionError((s,stamp,'unexplained unfilled signal'))
                    # Evaluate even a signal blocked by a current position as an independent opportunity.
                    if t is None and status=='已有持仓':
                        independent=simulate(s,bars[i:i+131],{stamp:signal},PARAMS,SLEEVE)['trades']
                    else:independent=[t] if t else []
                    isolated=independent[0] if independent else {}
                    events.append(dict(block=block,symbol=s,kind=kind,time=clk,stop=signal['stop'],price=signal['signal_price'],
                                       volume_ratio=features[kind,stamp],status=status,slot=bucket(clk),
                                       entry=t['entry_time'] if t else None,exit=t['exit_time'] if t else None,
                                       pnl=t['pnl'] if t else None,reason=t['reason'] if t else None,
                                       trade_return=t['return_pct'] if t else None,independent=isolated.get('return_pct'),forward26=ret))
        for (kind,label),p in portfolios.items():
            curve=[{'equity':e} for e in p['equity']]
            m=summary(p['trades'],curve,PARAMS['capital'])
            row=dict(block=block,kind=kind,label=label,signals=p['signals'],skipped=p['skip'],fills=m['trades'],
                     wins=m['wins'],avg=m['avg_trade_pct'],net=m['return_pct'],dd=m['max_drawdown_pct'],
                     profit=m['gross_profit'],loss=m['gross_loss'],added=p['added'],lost=p['lost'],fails=fail_counts[kind,label])
            if label in (VOLUME_CONTROL,SLOT_VOLUME):volume_experiment.append(row)
            elif label==BASE:periods.append(row)
            else:
                sensitivity[kind,label].append(row)
                candidates=near[kind,label]
                gaps=[r-mean(controls[kind,k]) for k,r in candidates if r is not None and controls[kind,k]]
                matched[kind,label].append(dict(block=block,candidates=len(candidates),mature=sum(r is not None for _,r in candidates),
                                                 matched=len(gaps),gap=mean(gaps) if gaps else None))
        print(start,end,'completed',flush=True)
    result=dict(params=PARAMS,checks=count,periods=periods,events=events,volume_experiment=volume_experiment,comparable=comparable,
                variants=[dict(kind=k,label=l,periods=rows,context=matched[k,l]) for (k,l),rows in sensitivity.items()])
    for kind in KINDS:
        selected=[r for r in events if r['kind']==kind]
        blocks=[r for r in periods if r['kind']==kind]
        assert len(selected)==sum(r['signals'] for r in blocks)
        assert sum(r['status']=='成交' for r in selected)==sum(r['fills'] for r in blocks)
        assert sum(r['status']=='已有持仓' for r in selected)==sum(r['skipped']['busy'] for r in blocks)
    (DATA/'entry-full-session.json').write_text(json.dumps(result,ensure_ascii=False,allow_nan=False),encoding='utf8')


if __name__=='__main__':
    run()
