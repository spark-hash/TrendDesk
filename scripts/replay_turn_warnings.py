"""Compare early warnings and the original trend confirmation on identical equity sessions."""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.store import SYMBOLS
from app.turn_warnings import TurnEpisode, warning_reading, watch_outcome
from scripts.replay_turns import REGIMES, outcome, regime, table, turning_reading
from app.market import calendar


def compare(folder):
    def read(symbol):
        return json.loads((folder / (symbol+'.json')).read_text('utf8'))
    spy = read('SPY')
    days = [b['time'][:10] for b in spy]
    assert days == [s.date().isoformat() for s in calendar().sessions_in_range(days[0],days[-1])]
    start = next(i for i, d in enumerate(days) if d >= '2015-01-01')
    closes = [b['close'] for b in spy]
    regimes = {i:regime(closes[i-251:i+1]) for i in range(start,len(spy))}
    events = []
    base=[]
    for symbol in SYMBOLS:
        bars = read(symbol)
        assert [b['time'][:10] for b in bars] == days
        base.extend(bars[i+20]['close']/bars[i+1]['open']-1 for i in range(start,len(bars)-20))
        for top in (True,False):
            side = '顶部' if top else '底部'
            episode = TurnEpisode(top)
            levels = {}
            for i in range(81,len(bars)):
                window = bars[i-81:i+1]
                reading = turning_reading(window,top)
                warning = warning_reading(window,top)
                assert warning['score'] is not None
                levels[i] = reading['level']
                first = levels[i] and not levels.get(i-1)
                new = episode.step(days[i],bars[i]['close'],warning,levels[i],i-81)
                if i < start:
                    continue
                for include,kind,reference in [(new,'预警',warning['reference']), (first,'确认',reading['pivot'])]:
                    if include:
                        events.append(dict(symbol=symbol,kind=kind,side=side,day=days[i],regime=regimes[i],
                                           horizons={str(n):outcome(bars,i,n,top,reference) for n in (5,20,60)}))
                        if kind == '预警':
                            events[-1].update(index=i,reference=reference)
            for e in events:
                if (e['symbol'],e['side'],e['kind']) != (symbol,side,'预警'):
                    continue
                i = e['index']
                if levels[i]:
                    e['status'] = '同日已有确认'
                    continue
                e['status'] = '到期' if i+20 < len(bars) else '未满期'
                for j in range(i+1,min(i+21,len(bars))):
                    result=watch_outcome(top,bars[j]['close'],e['reference'],levels[j],j-i)
                    if result=='已越过参考价':
                        e['status'] = '先失效'
                        break
                    if result=='已获趋势确认':
                        e.update(status='先预警后确认',lead=j-i)
                        break
    return events, days[start], days[-1], base


def timing(events):
    rows=[]
    for side in ('顶部','底部'):
        alerts=[e for e in events if e['side']==side and e['kind']=='预警']
        count=lambda state:sum(e['status']==state for e in alerts)
        leads=[e['lead'] for e in alerts if 'lead' in e]
        resolved=len(alerts)-count('同日已有确认')-count('未满期')
        rate=lambda n:f'{n/resolved:.1%}' if resolved else '—'
        rows.append([side,len(alerts),count('同日已有确认'),count('未满期'),resolved,
                     f'{len(leads)}（{rate(len(leads))}）',median(leads) if leads else '—',
                     f'{count("先失效")}（{rate(count("先失效"))}）',count('到期')])
    return rows


def timing_table(rows):
    heads=('方向','预警次数','当天已有确认','尚在观察','可评价提前预警','随后确认','提前中位天数','先越过参考价','到期仍无确认')
    return ('<div class="scroll"><table><tr>'+''.join('<th>'+h+'</th>' for h in heads)+'</tr>'+
            ''.join('<tr>'+''.join(f'<td>{v}</td>' for v in row)+'</tr>' for row in rows)+'</table></div>')


def report(events,start,end,base):
    parts=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>顶底预警与趋势确认回测</title><style>body{font:15px/1.6 system-ui;color:#e3ebe6;background:#131916;max-width:1250px;margin:auto;padding:24px}table{width:100%;border-collapse:collapse}th,td{padding:6px 10px;white-space:nowrap;text-align:right;border-bottom:1px solid #344039}.scroll{overflow:auto}summary{cursor:pointer}details{margin:16px 0}</style><script src="theme.js"></script><link rel="stylesheet" href="theme.css"><body class="research-report">
<h1>顶底预警能早几天？</h1>''',f'<p>{start} 至 {end}，八只美股 '+ '、'.join(SYMBOLS)+'。2014年日线预热，每个交易日收盘后只使用当时已有的82根日线计算，拐点右侧的两根K线也须已收盘。</p>',
    '<p>同向预警首次触发后观察20日，观察期间忽略重复提醒。同一段连续趋势确认只计首次。提前预警指触发当日尚未出现同向确认。随后每个收盘先检查是否越过预警时固定的近5日最高价或最低价，再检查是否获得原模型确认。提前天数只统计随后确认的配对，不代表距离实际最高或最低点的天数。</p>',
    timing_table(timing(events)),
    f'<p>同期基准：八只股票在任意交易日次日开盘入场，持有20日的 {len(base):,} 个标的日中，上涨占 {sum(v>0 for v in base)/len(base):.1%}，下跌占 {sum(v<0 for v in base)/len(base):.1%}。这是未按信号发生日期或股票权重匹配的粗略对照。</p>',
    '<p>方向收益从次日开盘算到第5、20或60个交易日收盘，顶部以下跌为正，底部以上涨为正。最大回撤列为最差单次的逐日收盘回撤。最后一列统计整个持有期内任何一次收盘突破原参考价（确认模型用原20日收盘极值）。各期限只纳入已走满的样本。下表预警含触发当日已经确认的情况。</p>']
    for label,subset in [('全部',events),*((g,[e for e in events if e['regime']==g]) for g in REGIMES),
                         ('2015–2021',[e for e in events if e['day']<'2022']),
                         ('2022年以来',[e for e in events if e['day']>='2022'])]:
        groups=defaultdict(list)
        for e in subset: groups[e['side'],e['kind']].append(e)
        parts += [f'<details {"open" if label=="全部" else ""}><summary>{label} · 预警与确认</summary>',
                  timing_table(timing(subset)) if label!='全部' else '',
                  table([(side,kind,groups[side,kind]) for side in ('顶部','底部') for kind in ('预警','确认')]),'</details>']
    parts.append('<p>按触发日的SPY波动、回撤和趋势划分牛市、熊市、危机、普通时期。固定股票池偏重大型科技股，样本与持有期有重叠。结果未计费用、滑点和借券成本。分数为规则计分，实际顶部、底部以及可交易胜率需另行定义和验证。</p></html>')
    return ''.join(parts)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('report',type=Path)
    args=parser.parse_args()
    events,start,end,base=compare(args.folder)
    args.report.write_text(report(events,start,end,base),encoding='utf8')
    for row in timing(events): print(*row)
