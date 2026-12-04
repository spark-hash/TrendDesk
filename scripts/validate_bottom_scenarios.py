"""Research-only comparison of the proposed bottom signals on the saved moomoo and SEC histories."""
import json
import sys
from bisect import bisect_left
from collections import defaultdict
from datetime import date
from html import escape
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.filings import TAGS
from app.market import calendar
from app.market_studies import ema
from app.store import SYMBOLS
from app.technicals import pivots
from app.turn_context import PEERS
from app.turn_warnings import TurnEpisode, warning_reading, watch_outcome
from app.turning import turning_reading

DATA = ROOT/'data/turning-replay-20261125'
WINDOWS = [('2018年四季度', '2018-10-01', '2018-12-31'),
           ('2020年流动性危机', '2020-02-20', '2020-03-23'),
           ('2022年加息年度', '2022-01-03', '2022-12-30')]
SCENARIOS = [x[0] for x in WINDOWS]+['牛市中10%–15%回调','财报恶化且持续走弱','财报增长且随大盘下跌']
VARIANTS = ('现版','仅改探底','仅改下影','两项合用')
HORIZONS = (5,10,20,60)


def read(name):
    return json.loads((DATA/(name+'.json')).read_text('utf8'))


def filings(symbol):
    data = read('sec/'+symbol)['facts']['us-gaap']
    groups = defaultdict(lambda:defaultdict(dict))
    for metric in ('revenue','profit'):
        for tag in TAGS[metric]:
            for r in data.get(tag,{}).get('units',{}).get('USD',[]):
                if r['form'] not in ('10-Q','10-K') or not r.get('start'):
                    continue
                length=(date.fromisoformat(r['end'])-date.fromisoformat(r['start'])).days
                if (75<=length<=105 if r['form']=='10-Q' else 350<=length<=380):
                    groups[r['filed'],r['accn'],r['form']][metric].setdefault(r['end'],r['val'])
    reports={}
    for (filed,acc,form),values in sorted(groups.items()):
        common=sorted(values['revenue'].keys() & values['profit'].keys())
        if len(common)<2: continue
        end=common[-1]
        if not 0<=(date.fromisoformat(filed)-date.fromisoformat(end)).days<=120: continue
        prior=next((p for p in reversed(common[:-1]) if 350<=(date.fromisoformat(end)-date.fromisoformat(p)).days<=380),None)
        if not prior or values['revenue'][prior]<=0: continue
        sales=values['revenue'][end]/values['revenue'][prior]-1
        income=values['profit'][end]
        diff=income-values['profit'][prior]
        reports[filed]=(end,form,acc,sales,income,diff)
    return reports


def corrections(spy):
    """Completed peak-to-recovery episodes; labels only, never input to signals."""
    c=[b['close'] for b in spy]
    peak=0
    tagged=set()
    episodes=[]
    for i in range(1,len(c)):
        if c[i]<c[peak]: continue
        depth=1-min(c[peak:i+1])/c[peak]
        if peak>=220 and .10<=depth<=.15 and c[peak]>mean(c[peak-199:peak+1])>mean(c[peak-219:peak-19]):
            tagged.update(j for j in range(peak+1,i) if c[j]<=c[peak]*.95)
            episodes.append((spy[peak]['time'][:10],spy[i]['time'][:10],depth))
        peak=i
    return tagged,episodes


def early_stage(rows):
    c=[b['close'] for b in rows]
    fast,slow=ema(c,5),ema(c,10)
    lows=pivots(rows[-24:],'low')
    higher=len(lows)>=2 and rows[lows[-1]-24]['low']>rows[lows[-2]-24]['low']
    return c[-1]>fast[-1] and fast[-1]>fast[-2] and c[-1]>slow[-1] and higher


def forward(bars,i,n):
    if i+n>=len(bars): return None
    entry=bars[i+1]['open']
    path=bars[i+1:i+n+1]
    return (path[-1]['close']/entry-1,min(0,min(b['low'] for b in path)/entry-1),
            max(0,max(b['high'] for b in path)/entry-1))


def validate():
    spy=read('SPY')
    days=[b['time'][:10] for b in spy]
    assert days==[s.date().isoformat() for s in calendar().sessions_in_range(days[0],days[-1])]
    corrections_days,periods=corrections(spy)
    events=[]
    for symbol in SYMBOLS:
        bars=read(symbol)
        assert [b['time'][:10] for b in bars]==days
        peer={b['time'][:10]:b['close'] for b in read(PEERS[symbol])}
        facts=filings(symbol)
        filed_dates=sorted(facts)
        watches=[TurnEpisode(False) for _ in VARIANTS]
        stages={}
        pending=[]
        for i in range(81,len(bars)):
            day=days[i]
            rows=bars[i-81:i+1]
            actual=warning_reading(rows,False)
            assert actual['score'] is not None
            factors=[25*int(f['passed']) for f in actual['factors']]
            pattern=actual["pattern"]
            s,label,w=pattern["research_points"],pattern["label"],actual["wick_detail"]["points"]
            confirm=turning_reading(rows,False)['level']
            stages[i]=(confirm,early_stage(rows))
            for variant,watch,sp,wp in zip(VARIANTS,watches,(factors[1],s,factors[1],s),(factors[2],factors[2],w,w)):
                triggered=factors[0]+factors[3]+sp+wp>=50 and (sp>=15 or wp>=15)
                if variant=='现版': assert triggered==actual['triggered']
                if not watch.step(day,rows[-1]['close'],dict(triggered=triggered,reference=actual['reference']),confirm,i-81):
                    continue
                if day<'2015-01-01': continue
                groups=[name for name,lo,hi in WINDOWS if lo<=day<=hi]
                if i in corrections_days and not groups: groups.append(SCENARIOS[3])
                j=bisect_left(filed_dates,day)-1
                filed=filed_dates[j] if j>=0 else None
                fact=None
                if filed and (date.fromisoformat(day)-date.fromisoformat(filed)).days<=150:
                    fact=facts[filed]
                    _,_,_,sales,income,diff=fact
                    spy20=spy[i]['close']/spy[i-20]['close']-1
                    ret20=bars[i]['close']/bars[i-20]['close']-1
                    draw=1-bars[i]['close']/max(b['close'] for b in bars[i-62:i+1])
                    if sales<0 and diff<0 and draw>=.15 and ret20<spy20 and ret20<0: groups.append(SCENARIOS[4])
                    if sales>0 and income>0 and diff>0 and spy20<=-.05 and ret20<0 and draw>=.10: groups.append(SCENARIOS[5])
                relative={n:100*(bars[i]['close']/bars[i-n]['close']-peer[day]/peer[days[i-n]])
                          for n in (1,5,10,20) if day in peer and days[i-n] in peer}
                ratios=[bars[k]['close']/peer[days[k]] for k in range(i-4,i+1) if days[k] in peer]
                slope=sum((k-2)*v for k,v in enumerate(ratios))/10 if len(ratios)==5 else None
                pending.append(dict(symbol=symbol,i=i,day=day,variant=variant,groups=groups,price=bars[i]['close'],
                                    ref=actual['reference'],label=label,relative=relative,slope=slope,filed=filed,fact=fact))
        for e in pending:
            i=e['i']
            e['status']='当日已确认' if stages[i][0] else '未满期'
            e['resolved']=i if stages[i][0] else None
            e['early']=None
            for j in range(i,min(i+21,len(bars))):
                if j>i:
                    status=watch_outcome(False,bars[j]['close'],e['ref'],stages[j][0],j-i)
                    if status: e.update(status=status,resolved=j)
                if stages[j][1] and e['early'] is None and e['status']!='已越过参考价': e['early']=j
                if e['resolved'] is not None: break
            e['resolved_day']=days[e['resolved']] if e['resolved'] is not None else None
            e['resolved_price']=bars[e['resolved']]['close'] if e['resolved'] is not None else None
            path=bars[i+1:(e['resolved'] if e['resolved'] is not None else len(bars)-1)+1]
            e['watch_mae']=min([0]+[b['low']/e['price']-1 for b in path])
            e['watch_mfe']=max([0]+[b['high']/e['price']-1 for b in path])
            e['returns']={n:forward(bars,i,n) for n in HORIZONS}
            e['spy']={n:forward(spy,i,n) for n in HORIZONS}
            e['post_confirm']={n:forward(bars,e['resolved'],n) for n in HORIZONS} if e['status'] in ('已获趋势确认','当日已确认') else {}
            events.append(e)
    return events,periods


def table(headers, rows):
    def cells(row, tag):
        return '<tr>'+''.join(f'<{tag}>{escape(str(v))}</{tag}>' for v in row)+'</tr>'
    return '<div class="scroll"><table>'+cells(headers,'th')+''.join(cells(row,'td') for row in rows)+'</table></div>'


def pct(v):
    return '—' if v is None else f'{v:.1%}'


def metrics(sample,n=20,after=False):
    key='post_confirm' if after else 'returns'
    taken=[e for e in sample if e[key].get(n) is not None]
    if not taken: return [0]+['—']*7
    vals=[e[key][n] for e in taken]
    # SPY entry date changes when measuring from confirmation. Benchmark only warning-entry rows here.
    paired=None if after else mean(e[key][n][0]-e['spy'][n][0] for e in taken)
    return [len(vals),pct(sum(v[0]>0 for v in vals)/len(vals)),pct(mean(v[0] for v in vals)),pct(paired),
            pct(median(v[1] for v in vals)),pct(min(v[1] for v in vals)),pct(median(v[2] for v in vals)),
            pct(mean(e['spy'][n][0] for e in taken)) if not after else '—']


def report(events,periods):
    parts=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>底部预警 · 六类场景验证</title>
<style>body{max-width:1320px;margin:auto;padding:24px;font:15px/1.65 system-ui;color:#e6ede8;background:#141a17}a,th{color:#baddc1}.scroll{overflow:auto}table{width:100%;border-collapse:collapse}th,td{padding:5px 9px;white-space:nowrap;text-align:right;border-bottom:1px solid #344039}h2,details{margin-top:24px}summary{cursor:pointer}</style><script src="theme.js"></script><link rel="stylesheet" href="theme.css"><body class="research-report">
<h1>底部预警 · 六类场景验证</h1><p>2015-01-02 至 2026-11-25 · AAPL、AMD、AMZN、GOOGL、META、MSFT、NVDA、TSLA。四套规则逐日并行，各自对同一轮观察去重。原版趋势确认与20日观察期限保持一致。</p>
<p>预警收盘记录，收益和固定期限盘中最大不利波动（MAE）、最大有利波动（MFE）从次日开盘起算。结果包含当天已确认的预警，每个期限只算有完整未来数据的事件。超额为每次与同进同出的 SPY 相减后取均值。未计交易成本。多个标的、窗口和基本面分组可能重叠。</p>
<details><summary>测试规则与场景定义</summary><p>探底改法：以第15至第3个交易日前的最低价为参照。收盘失守0分。盘中下穿并收回15分。次日低点守住参照且收盘继续走高25分，只在次日计。缩量收阳且低点在参照上方时，距离≤0.25 ATR且≤1%计持平20分；距离≤0.75 ATR且≤3%计抬高25分。形态互斥。前低被深度击穿后当天收回仅代表收回，未验证假跌破成立。</p>
<p>下影改法：量比、下影、振幅、收盘位置分别占10、7、4、4分。量比1至1.5线性增加，影长占比到50%、振幅到1 ATR封顶，收盘位置按日内区间线性计分。下影不足25%、量比低于1或振幅不足0.6 ATR时为0分。四组总分须≥50，且结构或下影至少15分。其余沿用现版。本次指定的一套候选值，没有用回测结果选参数。</p>
<p>2018取10月1日至年底。2020取2月20日至3月23日，持有期可延至反弹阶段。2022取全年，包括首次加息前的交易日。普通回调取SPY从历史收盘高点至收复期间最终最大跌幅10%–15%，高点须在上行200日均线上方；仅计已从高点回落至少5%的日期，排除前三个窗口。最终深度使用事后数据，仅用于划分回测样本。</p>
<p>财报采用SEC 10-Q的单季度或10-K的年度，营收与净利同比使用同一份申报中的可比期间，仅取信号日前已披露且距披露不超过150天的报告。恶化组要求两项同比下降、距63日收盘高点至少15%、20日收益为负且落后SPY。增长组要求两项同比增长且盈利为正，SPY近20日跌至少5%、个股同期下跌且距63日高点至少10%。两组检验共现，无法确定下跌原因。指标基于申报日，未纳入更早的业绩快报或盈利预期。</p>
<p>短线转强候选：站上EMA5及EMA10、EMA5上行、最近两处已确认低点抬高。拐点两侧各需两根已收盘日线。行业对照用 SOXX、XLK、XLY、XLC；XLC上市前缺测。不同周期相对涨跌为收益率差，另计算近5日股票/行业ETF比值的线性斜率。</p></details>''']
    parts.append('<p>符合深度与均线条件的完整回调区间（高点至收复）：'+
                 '、'.join(f'{a} 至 {b}（{d:.1%}）' for a,b,d in periods)+'。</p>')
    headers=['样本','上涨比例','均值收益','均值超额','盘中MAE中位','最差MAE','盘中MFE中位','同期SPY']
    for group in SCENARIOS:
        members=[e for e in events if group in e['groups']]
        parts+=['<h2>'+group+'</h2>',table(['模型']+headers,[[v,*metrics([e for e in members if e['variant']==v])] for v in VARIANTS])]
        base=[e for e in members if e['variant']=='现版']
        timing=[]
        for v in VARIANTS:
            es=[e for e in members if e['variant']==v]
            counts=[sum(e['status']==s for e in es) for s in ('当日已确认','已获趋势确认','已越过参考价','20日到期','未满期')]
            leads=[e['resolved']-e['i'] for e in es if e['status']=='已获趋势确认']
            timing.append([v,*counts,median(leads) if leads else '—'])
        parts+=['<details><summary>预警结局与各期限表现</summary>',table(['模型','当天确认','随后确认','先收盘破位','到期','未满期','随后确认中位天数'],timing),
                table(['模型','起算点','交易日']+headers,[[v,anchor,n,*metrics([e for e in members if e['variant']==v],n,after)]
                for v in VARIANTS for anchor,after in [('预警',False),('确认',True)] for n in HORIZONS]),'</details>']
        parts+=['<details><summary>现版每次预警与观察期间的风险</summary>',table(
            ['股票','首次日期','首次收盘','固定前低','结局','结局日期','结局收盘','期间MAE','期间MFE','先行转强天数¹','财报披露','财报期间末','申报号','相对行业1/5/10/20日（百分点）'],
            [[e['symbol'],e['day'],round(e['price'],2),round(e['ref'],2),e['status'],e['resolved_day'] or '—',
              round(e['resolved_price'],2) if e['resolved_price'] else '—',pct(e['watch_mae']),pct(e['watch_mfe']),
              e['early']-e['i'] if e['early'] is not None else '—',e['filed'] if e['fact'] else '—',
              e['fact'][0] if e['fact'] else '—',e['fact'][2] if e['fact'] else '—',
              ' / '.join(f"{e['relative'][n]:+.1f}" if n in e['relative'] else '—' for n in (1,5,10,20))]
             for e in sorted(base,key=lambda e:(e['day'],e['symbol']))]),'<p>期间MAE/MFE从首次收盘到观察结束，使用其后各日高低价；当天已确认观察时长为零。¹首次满足短线转强条件距预警的交易日数。</p></details>']
    base=[e for e in events if e['variant']=='现版']
    early=[e for e in base if e['early'] is not None and (e['resolved'] is None or e['early']<e['resolved'])]
    confirmed=[e for e in early if e['status']=='已获趋势确认']
    leads=[e['resolved']-e['early'] for e in confirmed]
    parts+=['<h2>短线转强与行业对照 · 全部现版预警</h2>',
            f'<p>在同日确认或观察结束前，{len(early)} 次出现候选短线转强。随后 {len(confirmed)} 次获得原趋势确认，'
            f'{sum(e["status"]=="已越过参考价" for e in early)} 次先收盘破位。成功配对的提前中位数为 {median(leads) if leads else "—"} 个交易日。</p>']
    samples=[('全部',base)]
    for n in (1,5,10,20):
        for positive in (True,False):
            samples.append((f'{n}日相对行业'+('正值' if positive else '零或负值'),[e for e in base if n in e['relative'] and (e['relative'][n]>0)==positive]))
    for positive in (True,False):
        samples.append(('近5日比值斜率'+('正值' if positive else '零或负值'),[e for e in base if e['slope'] is not None and (e['slope']>0)==positive]))
    parts+=[table(['触发日条件']+headers,[[s,*metrics(es)] for s,es in samples]),
            '<p>这八家公司为现有固定股票池，危机窗口之间并非独立重复试验。样本集中于科技与成长股，基本面分组只覆盖可配对的数据；结果为探索性对照。</p><p><a href="https://www.sec.gov/search-filings/edgar-application-programming-interfaces">SEC财报来源</a> · <a href="https://www.federalreserve.gov/monetarypolicy/openmarket.htm">美联储政策利率时间表</a> · <a href="https://www.federalreserve.gov/newsevents/pressreleases/monetary20200315a.htm">2020年3月政策说明</a></p></html>']
    return ''.join(parts)


if __name__=='__main__':
    events,periods=validate()
    out=ROOT/'web/bottom-scenario-validation.html'
    out.write_text(report(events,periods),encoding='utf8')
    for group in SCENARIOS:
        print(group,[(v,metrics([e for e in events if e['variant']==v and group in e['groups']])[:5]) for v in VARIANTS])
