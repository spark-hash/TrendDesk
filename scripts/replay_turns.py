"""Replay the production daily price/volume rules on local moomoo regular-session bars."""
import argparse
from collections import Counter, defaultdict
from html import escape
import json
from pathlib import Path
from statistics import mean, stdev
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.market import calendar
from app.store import SYMBOLS
from app.turning import turning_reading

REGIMES=('牛市','熊市','危机','普通')
WINDOWS={'2017 全年（上涨）':('2017-01-01','2017-12-31'),'2022 全年（熊市）':('2022-01-01','2022-12-31'),
         '疫情冲击与初期反弹':('2020-02-20','2020-06-30'),'2015 全年（震荡）':('2015-01-01','2015-12-31')}
MODELS=('大盘见顶','个股见顶','个股见底','原大盘见底')


def regime(prices):
    last=prices[-1]
    draw=1-last/max(prices[-252:])
    vol=stdev(prices[i]/prices[i-1]-1 for i in range(-20,0))*252**.5
    ma=mean(prices[-200:]); old=mean(prices[-220:-20])
    if vol>=.40 and draw>=.10: return '危机'
    if draw>=.15 or last<ma and ma<old: return '熊市'
    if last>ma and ma>old and last/prices[-64]-1>=.05: return '牛市'
    return '普通'


def outcome(bars,i,n,top,reference):
    if i+n>=len(bars): return None
    entry=bars[i+1]['open']
    curve_peak=1.; dd=0.; invalid=False
    for b in bars[i+1:i+n+1]:
        gain=(b['close']/entry-1)*(-1 if top else 1)
        equity=max(0,1+gain)
        curve_peak=max(curve_peak,equity)
        dd=min(dd,equity/curve_peak-1)
        invalid |= b['close']>reference if top else b['close']<reference
    return dict(ret=gain*100,dd=100*dd,invalid=bool(invalid))


def run(folder,old):
    symbols=['SPY',*SYMBOLS]
    series={s:json.loads((folder/(s+'.json')).read_text('utf8')) for s in symbols}
    days=[b['time'][:10] for b in series['SPY']]
    assert days==[s.date().isoformat() for s in calendar().sessions_in_range(days[0],days[-1])]
    first=next(i for i,d in enumerate(days) if d>='2015-01-01')
    assert first>=252
    closes=[b['close'] for b in series['SPY']]
    regimes={days[i]:regime(closes[i-251:i+1]) for i in range(first,len(days))}
    events=[]
    for symbol,bars in series.items():
        assert [b['time'][:10] for b in bars]==days
        assert all(0<b['low']<=min(b['open'],b['close'])<=max(b['open'],b['close'])<=b['high'] and b['volume']>=0 for b in bars)
        for top in ((True,) if symbol=='SPY' else (True,False)):
            previous=0
            for i in range(first-1,len(bars)):
                reading=turning_reading(bars[i-81:i+1],top)
                level=reading['level']
                if level and level!=previous and i>=first:
                    events.append(dict(model='大盘见顶' if symbol=='SPY' else ('个股见顶' if top else '个股见底'),
                         symbol=symbol,day=days[i],regime=regimes[days[i]],stage=reading['stage'],level=level,
                         previous=previous,score=reading['score'],pivot=reading['pivot'],pivot_date=reading['pivot_date'],
                         horizons={str(n):outcome(bars,i,n,top,reading['pivot']) for n in (5,20,60)}))
                previous=level
    # Existing market bottom includes dated credit-spread and VIX evidence. Import its
    # vintage-verified replay rather than applying the stock-price model to SPY bottoms.
    legacy=json.loads(old.read_text('utf8'))
    for e in legacy['events']:
        events.append(dict(model='原大盘见底',symbol='SPY',day=e['day'],regime=regimes[e['day']],
              stage=e['stage'],level=1 if e['stage']=='初步企稳' else 2,score=e['score'],
              pivot=e['floor'],pivot_date=e['floor_date'],horizons={n:dict(ret=v['ret'],dd=v['dd'],invalid=bool(v['broken'])) if v else None
              for n,v in e['horizons'].items()}))
    events.sort(key=lambda e:(e['day'],e['symbol'],e['model']))
    (folder/'events.json').write_text(json.dumps(events,ensure_ascii=False),encoding='utf8')
    return events,regimes,legacy['start'],legacy['end']


def summarize(events,n):
    values=[e['horizons'][str(n)] for e in events if e['horizons'][str(n)] is not None]
    if not values: return '0','—','—','—','—'
    count=len(values); wins=sum(v['ret']>0 for v in values)
    return (str(count),f'{wins/count:.1%}（{wins}/{count}）',f"{mean(v['ret'] for v in values):+.2f}%",
            f"{min(v['dd'] for v in values):.2f}%",str(sum(v['invalid'] for v in values)))


def table(groups):
    parts=['<div class="scroll"><table><thead><tr><th>条件</th><th>模型</th><th>持有日</th><th>样本</th><th>方向命中率</th><th>平均方向收益</th><th>最差单次回撤</th><th>突破原极值次数</th></tr></thead><tbody>']
    for name,model,events in groups:
        for n in (5,20,60):
            cells=[escape(str(x)) for x in (name,model,n,*summarize(events,n))]
            parts.append('<tr>'+''.join('<td>'+x+'</td>' for x in cells)+'</tr>')
    return ''.join(parts)+'</tbody></table></div>'


def report(events,regimes,start,end,folder):
    counts=Counter(regimes.values())
    by_model={m:[e for e in events if e['model']==m] for m in MODELS}
    pieces=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>顶底信号分期回测 · TrendDesk</title>
<style>body{background:#131916;color:#e6ede9;font:15px/1.6 system-ui;margin:auto;padding:24px;max-width:1320px}h1,h2{line-height:1.3}details,p{margin:14px 0}summary{cursor:pointer;font-weight:600}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}td,th{padding:5px 10px;border-bottom:1px solid #344039;white-space:nowrap;text-align:right}td:first-child,th:first-child{text-align:left}th{color:#b6d7bc}a{color:#b6d7bc}</style><script src="theme.js"></script><link rel="stylesheet" href="theme.css"><body class="research-report">
<h1>美股顶底信号分期回测</h1>''',f'<p>{min(regimes)} 至 {max(regimes)} · SPY 与八只个股 · moomoo 常规时段前复权日线 · 日线价量反转 v1。</p>',
    '<p>八只个股为 '+ '、'.join(SYMBOLS)+'，使用固定的现有自选样本，有幸存者与科技股集中偏差。2014 年数据用于预热。大盘见顶使用 SPY 的五项价量条件，个股用各自的行情分别计算两个方向。</p>',
    f'<p>原大盘见底使用原版 SPY、VIX 和信用利差规则，仅 {start} 至 {end} 有上次逐日核验的宏观历史版本。超出范围的窗口显示「无覆盖」。<a href="https://fred.stlouisfed.org/series/BAMLH0A0HYM2">信用利差数据范围 ↗</a></p>',
    '<p>阶段首次出现或阶段切换时计一次，同一阶段连续多日不重复。初步与较强均计入汇总，包含从较强退回初步的情况。股票之间、同一轮行情内及持有期之间均可能重叠。分组归属取触发日，持有期允许跨出分组。每列只计算已满期事件。</p>',
    '<p>次日开盘至第 N 日收盘。见底时上涨为命中，见顶时下跌为命中，平盘不计胜。方向收益在顶部取标的涨跌幅的相反数，底部取原值。回撤按入场及每日收盘路径的滚动峰值计算；顶部用等名义一倍空头权益估算，权益下限为零。突破原极值指期内收盘严格越过触发时的前高或前低。假设无摩擦，未计佣金、滑点、借券费用或强平，结果为事件研究。</p>',
    '<h2>按触发日市场环境</h2><p>每天仅用截至该日的 SPY 收盘。先判危机（20日收益率样本标准差年化 ≥40%，且距252日高点回撤 ≥10%），再判熊市（回撤 ≥15%，或低于MA200且MA200低于20日前）。牛市需高于上行MA200且63日涨幅 ≥5%；其余记普通。环境只用于分组，不参与评分。</p>',
    '<p>'+' · '.join(f'{g} {counts[g]} 个交易日' for g in REGIMES)+'</p>']
    for g in REGIMES:
        pieces+=['<details open><summary>'+g+'</summary>',table([(g,m,[e for e in by_model[m] if e['regime']==g]) for m in MODELS]),'</details>']
    pieces+=['<details><summary>同期基准：在相同环境任意交易日入场</summary><p>区间与新价量模型一致。每个可用标的日各占一个样本，按次日开盘入场。</p>',
             '<div class="scroll"><table><tr><th>环境</th><th>范围</th><th>持有日</th><th>样本</th><th>上涨比例</th><th>下跌比例</th><th>平均涨跌</th></tr>']
    baseline=defaultdict(list)
    for symbol in ['SPY',*SYMBOLS]:
        bars=json.loads((folder/(symbol+'.json')).read_text('utf8'))
        for i,b in enumerate(bars):
            g=regimes.get(b['time'][:10])
            if not g: continue
            for n in (5,20,60):
                if i+n<len(bars):
                    baseline[g,'SPY' if symbol=='SPY' else '八只个股',n].append(bars[i+n]['close']/bars[i+1]['open']-1)
    for (g,universe,n),v in sorted(baseline.items()):
        pieces.append(f'<tr><td>{g}</td><td>{universe}</td><td>{n}</td><td>{len(v)}</td><td>{sum(x>0 for x in v)/len(v):.1%}</td><td>{sum(x<0 for x in v)/len(v):.1%}</td><td>{mean(v):+.2%}</td></tr>')
    pieces+=['</table></div></details>']
    pieces+=['<h2>历史窗口</h2>']
    for title,(lo,hi) in WINDOWS.items():
        pieces+=['<details><summary>'+title+' · '+lo+' 至 '+hi+'</summary>',
            table([(title,m,[e for e in by_model[m] if lo<=e['day']<=hi]) for m in MODELS if m!='原大盘见底']),
            '<p>原大盘见底在此窗口无覆盖。</p></details>']
    for title,field in [('初步与较强','stage'),('按触发分数','score'),('按标的','symbol')]:
        groups=defaultdict(list)
        for e in events: groups[(e['model'],e[field])].append(e)
        pieces+=['<details><summary>'+title+'</summary>',table([(str(k),m,v) for (m,k),v in sorted(groups.items())]),'</details>']
    pieces+=['<h2>单只股票分期</h2>']
    for symbol in SYMBOLS:
        pieces+=['<details><summary>'+symbol+'</summary>',
                 table([(g,m,[e for e in by_model[m] if e['regime']==g and e['symbol']==symbol])
                        for g in REGIMES for m in ('个股见顶','个股见底')]),'</details>']
    return ''.join(pieces)+'</html>'


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('legacy_results',type=Path)
    parser.add_argument('report_file',type=Path)
    args=parser.parse_args()
    e,r,s,t=run(args.folder,args.legacy_results)
    args.report_file.write_text(report(e,r,s,t,args.folder),encoding='utf8')
    print('交易日',len(r),'事件',len(e))
    for g in REGIMES:
        for m in MODELS:
            print(g,m,*summarize([x for x in e if x['model']==m and x['regime']==g],20))
