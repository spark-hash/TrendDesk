"""Replay the live volume estimator on archived regular-session bars, with the daily bar as truth."""
import gzip
import json
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from hashlib import sha256
from html import escape
from itertools import groupby
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.market import ET, bounds, calendar
from app.provider import MoomooProvider
from app.session_volume import LOW_VOLUME_RATIO, buckets, valid_volume, volume_band, volume_reading
from app.store import SYMBOLS
from scripts.validate_pullback_volume import CACHE, SYMBOLS as HOLDOUT
from scripts.review_workbench import WINDOWS

OUTPUT = ROOT/'data/session-volume-replay'
TIMES = ('开盘后 30 分钟', '午盘 12:00', '收盘前 30 分钟')
THRESHOLD = 1.5


def primary_sources():
    for symbol in HOLDOUT:
        yield symbol, '2023-07-03', '2024-12-31', CACHE/(symbol+'.json.gz')
    for symbol in SYMBOLS:
        for start, end in WINDOWS:
            digest = sha256(json.dumps([symbol, start, end, '2026-11-26', 'QFQ-RTH-start-v2']).encode()).hexdigest()
            yield symbol, start, end, ROOT/'data/backtests'/(digest+'.json.gz')
    yield 'SPY', '2023-07-03', '2026-11-25', OUTPUT/'SPY.json.gz'


def additional_early_sources():
    existing=list(primary_sources())
    for symbol in list(HOLDOUT)+list(SYMBOLS)+['SPY']:
        for label in calendar().early_closes:
            day=str(label.date())
            if ('2018-01-01'<=day<='2026-11-25' and
                    not any(s==symbol and start<=day<=end for s,start,end,_ in existing)):
                yield symbol,day,day,OUTPUT/'early'/symbol/(day+'.json.gz')


def fetch_early():
    provider=MoomooProvider()
    try:
        provider.connect(11111)
        for symbol, sessions in groupby(additional_early_sources(),key=lambda x:x[0]):
            missing=[(day,path) for _,day,_,path in sessions if not path.exists()]
            if not missing:continue
            first=str(calendar().sessions_window(missing[0][0],-21)[0].date())
            daily=provider.history(symbol,'1D',first,missing[-1][0])
            for day,path in missing:
                start=str(calendar().sessions_window(day,-21)[0].date())
                intraday=provider.history(symbol,'15m',start,day)
                path.parent.mkdir(parents=True,exist_ok=True)
                with gzip.open(path.with_suffix('.tmp'),'wt',encoding='utf8') as f:
                    json.dump({'1D':[b for b in daily if start<=b['time'][:10]<=day],'15m':intraday},f)
                path.with_suffix('.tmp').replace(path)
            print('补齐提前收盘缓存',symbol,len(missing),flush=True)
    finally:
        provider.close()


def fetch_benchmark():
    path=OUTPUT/'SPY.json.gz'
    if path.exists():
        return
    provider=MoomooProvider()
    try:
        provider.connect(11111)
        first,end=date(2023,5,1),date(2026,11,25)
        frames={'1D':provider.history('SPY','1D',str(first),str(end)), '15m':[]}
        while first<=end:
            last=min(first+timedelta(days=300),end)
            frames['15m'].extend(provider.history('SPY','15m',str(first),str(last)))
            first=last+timedelta(days=1)
        OUTPUT.mkdir(exist_ok=True)
        with gzip.open(path.with_suffix('.tmp'),'wt',encoding='utf8') as f:
            json.dump(frames,f)
        path.with_suffix('.tmp').replace(path)
    finally:
        provider.close()


def replay():
    rows, skipped = [], Counter()
    for symbol, start, end, path in [*primary_sources(), *additional_early_sources()]:
        with gzip.open(path, 'rt', encoding='utf8') as stream:
            frames = json.load(stream)
        daily = {b['time'][:10]: b for b in frames['1D']}
        minutes = defaultdict(list)
        for b in frames['15m']:
            minutes[b['time'][:10]].append(b)
        for d in calendar().sessions_in_range(start, end):
            day = str(d.date())
            actual = daily.get(day, {}).get('volume')
            day_bars = minutes[day]
            volumes = buckets(day_bars, day, 15)
            if not valid_volume(actual) or not actual or not volumes:
                skipped['缺日线量或完整常规盘'] += 1
                continue
            history = [str(x.date()) for x in calendar().sessions_window(calendar().previous_session(day), -20)]
            daily_history = [daily[t] for t in history if t in daily]
            volume_history = [b for t in history for b in minutes[t]]
            opening, closing = (t.astimezone(ET) for t in bounds(day))
            checkpoints = [opening+timedelta(minutes=30), opening.replace(hour=12, minute=0),
                           closing-timedelta(minutes=30)]
            predictions = []
            for name, cutoff in zip(TIMES, checkpoints):
                n, remainder = divmod(int((cutoff-opening).total_seconds()), 900)
                assert not remainder and 0 < n < len(volumes)
                quote = dict(time=cutoff.isoformat(), volume=sum(volumes[:n]))
                v = volume_reading(cutoff, quote, True, daily_history, volume_history, [], THRESHOLD)
                if v['estimate'] is None:
                    skipped[v['status']] += 1
                    break
                predictions.append(dict(symbol=symbol, day=day, session='提前收盘' if closing.hour<16 else '普通交易日',
                    checkpoint=name, cutoff=cutoff.isoformat(), cumulative=quote['volume'], estimate=v['estimate'],
                    actual=actual, baseline=v['baseline'], predicted=v['ratio']>=THRESHOLD,
                    heavy=actual>=v['baseline']*THRESHOLD, aligned=v['aligned'],
                    profile_days=v['samples'], full_bar_ratio=sum(volumes)/actual))
            if len(predictions)==len(TIMES):
                rows.extend(predictions)
    assert len({(r['symbol'],r['day'],r['checkpoint']) for r in rows})==len(rows)
    return rows, skipped


def pct(x,n):
    return round(100*x/n, 1) if n else None


def summary(rows):
    n=len(rows)
    tp=sum(r['predicted'] and r['heavy'] for r in rows)
    fp=sum(r['predicted'] and not r['heavy'] for r in rows)
    fn=sum(not r['predicted'] and r['heavy'] for r in rows)
    tn=n-tp-fp-fn
    errors=[100*(r['estimate']/r['actual']-1) for r in rows]
    return dict(n=n, days=len({r['day'] for r in rows}), actual=tp+fn, tp=tp, fp=fp, fn=fn, tn=tn,
                accuracy=pct(tp+tn,n), baseline=pct(tn+fp,n), precision=pct(tp,tp+fp), recall=pct(tp,tp+fn),
                abs_error=round(median(map(abs,errors)),1), bias=round(median(errors),1),
                bar_coverage=round(median(r['full_bar_ratio'] for r in rows)*100,1))


def write_band_report(rows):
    body=[]
    for session in ('普通交易日','提前收盘'):
        sample=[r for r in rows if r['session']==session]
        days=len({r['day'] for r in sample})
        body.append(f'<h2>{session}</h2><p>{days} 个日期，{len(sample)//len(TIMES):,} 个标的日。每个时点沿用相同样本。</p>')
        body.append('<div><table><thead><tr><th>美东时点</th><th>预测档位</th><th>预测次数</th><th>预测正确</th><th>收盘实际次数</th><th>提醒命中率</th><th>实际抓到率</th></tr></thead><tbody>')
        for checkpoint in TIMES:
            pairs=Counter((volume_band(r['estimate']/r['baseline'],THRESHOLD),
                           volume_band(r['actual']/r['baseline'],THRESHOLD)) for r in sample if r['checkpoint']==checkpoint)
            for band in ('缩量','平量','放量'):
                predicted=sum(n for (p,a),n in pairs.items() if p==band)
                actual=sum(n for (p,a),n in pairs.items() if a==band)
                hit=pairs[band,band]
                rates=['—' if not n else f'{100*hit/n:.1f}%' for n in (predicted,actual)]
                cells=[checkpoint,band,predicted,hit,actual,*rates]
                body.append('<tr>'+''.join(f'<td>{c}</td>' for c in cells)+'</tr>')
        body.append('</tbody></table></div>')
    html=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>成交量三档历史表现</title><link rel="stylesheet" href="/static/style.css"><script src="/static/theme.js"></script><link rel="stylesheet" href="/static/theme.css">
<style>main{{padding:1rem 3vw;max-width:70rem;margin:auto}}main p,main h2{{margin:.8rem 0}}main div{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap}}th,td{{padding:.4rem .8rem;border-bottom:1px solid var(--border);text-align:right}}</style>
<main><h1>成交量三档历史表现</h1><p>按前 20 个交易日日均量比较：低于 {LOW_VOLUME_RATIO:.2f} 倍为缩量，达到 {THRESHOLD:.2f} 倍为放量，中间为平量。此表使用固定门槛。</p>
<p>命中率表示发出该档提醒后，收盘仍属于该档的比例。抓到率表示实际属于该档的交易日中，有多少在当时被识别出来。</p>
<p>16 只股票及 SPY。普通交易日分批覆盖 2023 年 7 月至 2026 年 11 月，提前收盘的有效样本自 2018 年 12 月起。历史以 15 分钟线累计量代替实盘报价累计量，收盘取日线成交量。仅使用预测当时已知的数据。</p>'''
    (ROOT/'web/session-volume-replay.html').write_text(html+''.join(body)+'</main></html>',encoding='utf8')


def main():
    rows, skipped = replay()
    write_band_report(rows)
    OUTPUT.mkdir(exist_ok=True)
    with gzip.open(OUTPUT/'predictions.json.gz','wt',encoding='utf8') as f:
        json.dump(rows,f,ensure_ascii=False,separators=(',',':'),allow_nan=False)
    groups=defaultdict(list)
    for row in rows:
        for label in ('全部标的',row['symbol']):
            groups[label,row['session'],row['checkpoint']].append(row)
    sections=[]
    for label in dict.fromkeys(['全部标的','SPY']+sorted({r['symbol'] for r in rows})):
        table=[]
        for session in ('普通交易日','提前收盘'):
            for name in TIMES:
                items=groups[label,session,name]
                if not items:continue
                s=summary(items)
                if label in ('全部标的','SPY'):print(label,session,name,s)
                cells=[session,name,s['days'],s['n'],s['actual'],s['tp'],s['fp'],s['fn'],s['tn']]+[
                    '—' if s[k] is None else f'{s[k]:.1f}%' for k in
                    ('accuracy','baseline','precision','recall','abs_error','bias','bar_coverage')]
                table.append('<tr>'+''.join('<td>'+escape(str(c))+'</td>' for c in cells)+'</tr>')
        headings='交易时段 检查点 日期数 标的日 实际放量 报对 误报 漏报 正确未报 准确率 全报不放量 提醒命中率 放量抓到率 绝对误差中位数 有符号误差中位数 分时合计/日线中位数'.split()
        sections.append('<h2>'+escape(label)+'</h2><div><table><thead><tr>'+''.join('<th>'+x+'</th>' for x in headings)
                        +'</tr></thead><tbody>'+''.join(table)+'</tbody></table></div>')
    early=sorted({r['day'] for r in rows if r['session']=='提前收盘'})
    print('提前收盘日期',early,'排除',dict(skipped))
    report='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>全天成交量估算历史验证</title><style>body{font:15px/1.65 system-ui;margin:2vw;color:#192a31}div{overflow:auto}table{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}td,th{padding:.35rem .6rem;border-bottom:1px solid #ccd8db;text-align:right}th{background:#eef3f4}p{max-width:85ch}</style>
<h1>全天成交量估算历史验证</h1><p>常规时段，以前 20 个交易日的日均量乘 1.5 判定当天实际放量。三个时点共用同一组标的日。预测只读取当时已收盘的 15 分钟成交量累计和此前历史，复用工作台的估算函数。收盘真值使用当日日线成交量。</p>
<p>历史没有逐笔保存的实盘累计报价。这里用常规盘分时累计量代替；末列展示全天分时合计与日线量的中位比值，以便判断口径差异。绝对误差取 |预测量 / 实际量 − 1|，有符号误差为负表示低估。命中率的分母为发出的提醒，抓到率的分母为实际放量日。分母为零时显示横线。</p>
<p>JPM、XOM、UNH、CAT、PG、WMT、DIS、CSCO 覆盖 2023-07-03 至 2024-12-31。NVDA、AAPL、MSFT、TSLA、AMD、AMZN、META、GOOGL 覆盖 2025-05-29 至 2026-11-25。SPY 覆盖 2023-07-03 至 2026-11-25。</p>'''
    report+='<p>检查点用美东时间。常规交易日为 10:00、12:00、15:30，13:00 提前收盘时为 10:00、12:00、12:30。模型优先取过去 20 个交易日中等长交易时段的成交进度中位数；等长样本少于 5 个时按开收盘之间经过的时间比例折算。</p>'
    report+='<p>提前收盘组从 2018 年起抽取全部提前收盘日，17 只标的固定，和原样本去重。有效日期为 '+ '、'.join(early)+'。排除 '+str(sum(skipped.values()))+' 个标的日（'+escape(str(dict(skipped)))+'）。</p>'
    (OUTPUT/'成交量预测回测.html').write_text(report+''.join(sections)+'</html>',encoding='utf8')


if __name__=='__main__':
    if '--fetch' in sys.argv:
        fetch_benchmark()
        fetch_early()
    elif '--fetch-early' in sys.argv:
        fetch_early()
    main()
