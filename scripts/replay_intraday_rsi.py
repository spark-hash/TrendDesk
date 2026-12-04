"""Replay the workstation's closed five-minute RSI observations using OpenD."""
import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta
from itertools import groupby
from pathlib import Path
from statistics import mean

from app.extended_hours import session_view
from app.market import ET, calendar, parse_time
from app.market_studies import extended_momentum
from app.provider import MoomooProvider
from app.technicals import pivots


def observe(rows, result):
    def record(index, name, side):
        for horizon in (3, 6, 12):
            future = rows[index+1:index+1+horizon]
            if len(future) != horizon:
                continue
            entry = future[0]['open']
            move = side*(future[-1]['close']/entry-1)*100
            adverse = min(0, min(side*(b['low' if side==1 else 'high']/entry-1)*100 for b in future))
            group = '常规盘' if rows[index]['session']=='regular' else '扩展时段'
            result[group, name, horizon*5].append((move, adverse))

    for i in range(1, len(rows)):
        before, now = rows[i-1]['rsi6'], rows[i]['rsi6']
        if before is None or now is None:
            continue
        for threshold in (30, 20):
            if before >= threshold > now:
                record(i, f'RSI(6) 跌入 {threshold}', 1)
    for field, sign, label in [('low', -1, '底'), ('high', 1, '顶')]:
        positions = pivots(rows, field)
        for a,b in zip(positions,positions[1:]):
            first, second = rows[a], rows[b]
            if b-a<3 or sign*(second[field]-first[field])<=0:
                continue
            if any(row[key] is None for row in (first,second) for key in ('rsi6','rsi')):
                continue
            signals=[sign*(second[key]-first[key])<0 for key in ('rsi6','rsi')]
            group={(True,True):'两者都有',(True,False):'仅 6',(False,True):'仅 14',(False,False):'两者都无'}[tuple(signals)]
            record(b+2, f'{label}部拐点 · {group}', -sign)


def main():
    p=argparse.ArgumentParser()
    p.add_argument('start',type=date.fromisoformat)
    p.add_argument('end',type=date.fromisoformat)
    p.add_argument('out',type=Path)
    p.add_argument('--port',type=int,default=11111)
    args=p.parse_args()
    days=[d.date() for d in calendar().sessions_in_range(args.start,args.end)]
    symbols='AAPL AMD AMZN GOOGL META MSFT NVDA TSLA'.split()
    result=defaultdict(list)
    counts={}
    client=MoomooProvider()
    try:
        client.connect(args.port)
        for symbol in symbols:
            raw=client.history(symbol,'5m',start=str(args.start-timedelta(days=1)),end=str(args.end),all_sessions=True)
            by_date=defaultdict(list)
            for row in raw:
                t=parse_time(row['time']).astimezone(ET)
                by_date[t.date()+timedelta(days=int(t.hour>=20))].append(row)
            counts[symbol]=0
            for day in days:
                view=session_view(symbol,day,by_date[day-timedelta(days=1)]+by_date[day],datetime.now(ET))
                bars=extended_momentum(view['bars'],view['momentum_history'])
                counts[symbol]+=len(bars)
                # Session boundaries and missing bars end both a pivot pair and a forward observation.
                for _,segment in groupby(enumerate(bars),key=lambda pair:(pair[1]['session'],parse_time(pair[1]['time']).timestamp()-300*pair[0])):
                    observe([b for _,b in segment],result)
    finally:
        client.close()
    lines=['# 五分钟 RSI 历史对照','',f'{args.start} 至 {args.end}，{len(days)} 个美股交易日。已收盘五分钟线数量：'+
           '、'.join(f'{s} {n}' for s,n in counts.items())+'。',
           '', '超卖按从阈值上方或等于阈值首次收在阈值下方统计，同一轮下跌可能先后进入两组。底部和顶部对照均要求价格创出更低低点或更高高点，两个 RSI 均有读数，第二拐点右侧两根已收盘。底部看涨、顶部看跌。所有观察从下一根开盘计，同一时段内连续持有至期末，缺线和跨时段剔除。扩展时段汇总夜盘、盘前、盘后。命中为期末严格往预期方向移动。MAE 是持有期间最大不利波动（每笔计算后取平均）。可能有重叠样本，没有计入费用、价差和滑点。','']
    for group in ('常规盘','扩展时段'):
        lines += [f'## {group}','','| 观察条件 | 持有分钟 | 样本 | 命中率 | 平均方向收益 | 平均 MAE |','|---|---:|---:|---:|---:|---:|']
        for label in ['RSI(6) 跌入 30','RSI(6) 跌入 20']+[f'{side}部拐点 · {kind}' for side in ('底','顶') for kind in ('仅 6','仅 14','两者都有','两者都无')]:
            for h in (15,30,60):
                values=result[group,label,h]
                if values:
                    lines.append(f'| {label} | {h} | {len(values)} | {mean(v>0 for v,_ in values):.1%} | {mean(v for v,_ in values):+.3f}% | {mean(a for _,a in values):.3f}% |')
                else:
                    lines.append(f'| {label} | {h} | 0 | — | — | — |')
        lines.append('')
    args.out.write_text('\n'.join(lines),encoding='utf-8')


if __name__=='__main__':
    main()
