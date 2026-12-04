"""Render the frozen entry replay and replay the opening-hour execution filter."""
from hashlib import sha256
from html import escape
import json
from statistics import mean

from replay_entry_factors import (
    DATA, KINDS, PARAMS, ROOT, SLEEVE, SLOT_VOLUME, STRATEGIES, SYMBOLS,
    VOLUME_CONTROL, WINDOWS, load, simulate, summary,
)
from app.market import bar_end


def without_opening_hour(events):
    results = {}
    for block, (start, end) in enumerate(WINDOWS, 1):
        portfolios = {kind: [] for kind in KINDS}
        for symbol in SYMBOLS:
            digest = sha256(json.dumps([symbol, start, end, '2026-11-26', 'QFQ-RTH-start-v2']).encode()).hexdigest()
            bars = [b for b in load(DATA / 'backtests' / (digest + '.json.gz'))['15m'] if start <= b['time'][:10] <= end]
            stamps = {bar_end(b, '15m').isoformat(): b['time'] for b in bars}
            for kind in KINDS:
                signals = {stamps[e['time']]: {'signal_time': e['time'], 'stop': e['stop']} for e in events
                           if e['block'] == block and e['symbol'] == symbol and e['kind'] == kind and e['time'][11:16] > '10:30'}
                portfolios[kind].append(simulate(symbol, bars, signals, PARAMS, SLEEVE))
        for kind, sims in portfolios.items():
            curve = [{'equity': sum(p['equity'] for p in bucket)} for bucket in zip(*(s['curve'] for s in sims), strict=True)]
            metrics = summary([t for s in sims for t in s['trades']], curve, PARAMS['capital'])
            results[kind, block] = dict(net=metrics['return_pct'], dd=metrics['max_drawdown_pct'], fills=metrics['trades'])
    return results


def table(headings, rows):
    head = ''.join(f'<th scope="col">{escape(h)}</th>' for h in headings)
    body = ''.join('<tr>' + ''.join(f'<td>{escape(str(c))}</td>' for c in row) + '</tr>' for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def pct(value):
    return '—' if value is None else f'{value:+.2f}%'


def render(data):
    events = data['events']
    baseline = {(p['kind'], p['block']): p for p in data['periods']}
    volumes = {(p['kind'], p['block'], p['label']): p for p in data['volume_experiment']}
    opening = without_opening_hour(events)
    out = ['''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>全交易时段开仓评分回测 · TrendDesk</title>
<style>:root{color-scheme:dark}body{margin:auto;max-width:86rem;background:#101614;color:#e4ece7;font:16px/1.65 system-ui,sans-serif;padding:2rem clamp(1rem,4vw,4rem)}h1,h2{line-height:1.25}h2{margin-top:1.8em}a,th,summary{color:#b7e7a7}.scroll{overflow:auto}table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:.45rem .65rem;border-bottom:1px solid #3b4841}th{white-space:nowrap}details{margin:1rem 0}summary{cursor:pointer}small{color:#b4c6ba}</style><script src="theme.js"></script><link rel="stylesheet" href="theme.css">
<body class="research-report"><main><a href="/">返回工作台</a><h1>全交易时段开仓评分回测</h1>''',
           f"<p>{'、'.join(SYMBOLS)}，2025-05-29 至 2026-11-25。逐根检查 {data['checks']:,} 根常规时段 15 分钟 K 线，包含提前收市日。用同一套实时条件重放当时已收盘的数据，连续满足只记首次。以下均为历史模拟。</p>",
           '<p>每半年每个策略从 10 万美元起步，八股等额分配资金。下一根开盘成交，每笔风险上限为该股资金的 1%，止盈为初始风险的两倍，最多持有 130 根，允许隔夜。单边手续费 2.5 基点、滑点 5 基点。同根触及止盈和止损时按止损处理，期末平仓。放量门槛为前 20 根平均量的 1.5 倍。</p>',
           '<h2 id="baseline">原规则表现</h2>']
    rows = []
    for (kind, block), p in sorted(baseline.items()):
        rows.append([STRATEGIES[kind], ' 至 '.join(WINDOWS[block-1]), p['signals'], p['fills'], p['wins'],
                     f"{p['wins']/p['fills']:.1%}", pct(p['avg']), pct(p['net']), f"{p['dd']:.2f}%"])
    out.append(table(['策略','测试窗口','触发','成交','盈利笔数','净胜率','单笔净均值','组合净收益','最大回撤'], rows))
    out.append('<p>胜率分母是模拟成交笔数。组合回撤用每根收盘时的八股合计权益计算。每个测试窗口独立起算。</p><h2>哪些时间触发</h2>')
    rows = []
    for kind in KINDS:
        for slot in sorted({e['slot'] for e in events}):
            group = [e for e in events if e['kind']==kind and e['slot']==slot]
            filled = [e['trade_return'] for e in group if e['trade_return'] is not None]
            rows.append([STRATEGIES[kind], slot, len(group), len(filled), sum(v>0 for v in filled),
                         pct(mean(filled)) if filled else '—'])
    out.append(table(['策略','信号收盘（美东）','触发','成交','盈利笔数','单笔净均值'], rows))
    out.append('<h2>两项时段对照</h2><p>第一项跳过收盘时间截至 10:30（含）的原始提醒，其余提醒重新模拟成交和仓位。第二项把每根量能与过去 20 个有同一时刻数据的交易日均量比较，仍要求 1.5 倍。原量比和新量比只在两者均有数据时比较，两个方案各自重新识别首次触发。差值均为实验收益减对照收益。</p>')
    out.append(f"<p>同一时刻量比有效覆盖 {data['comparable']:,} / {data['checks']:,} 根。两个对照均在看过原样本后提出。</p>")
    rows = []
    for kind in KINDS:
        for block in range(1,4):
            base = baseline[kind, block]
            for title, ctrl, alt in [('跳过首小时提醒', base, opening[kind,block]),
                                     ('同一时刻量比', volumes[kind,block,VOLUME_CONTROL],volumes[kind,block,SLOT_VOLUME])]:
                rows.append([STRATEGIES[kind],block,title,f"{ctrl['fills']} → {alt['fills']}",pct(ctrl['net']),pct(alt['net']),
                             f"{alt['net']-ctrl['net']:+.2f}",f"{ctrl['dd']:.2f}% → {alt['dd']:.2f}%"])
    out.append(table(['策略','半年','改动','成交笔数','对照净收益','实验净收益','差值（百分点）','最大回撤'],rows))
    out.append('<p>回调转强最值得再测的是放量的计算方式。同一时刻量比在三个窗口都改善了组合收益和回撤。突破只在两个窗口改善收益。跳过首小时的两种策略在三个窗口均有改善，同时大幅减少了成交。后续可用新股票、新日期，并与随机删去相近数量提醒的结果比较，再决定是否采用。</p>')
    out.append('<h2>逐项移除开仓条件</h2><p>原信号全部条件齐备，均为 100 分。为评估每项的筛选作用，每次只移除一项，重新去重并模拟全部仓位。新增和消失按信号时间统计。去掉条件可能让同一段行情更早触发，也可能占用后续仓位。</p>')
    for kind in KINDS:
        out.append(f'<h3>{STRATEGIES[kind]}</h3>')
        rows = []
        for variant in data['variants']:
            if variant['kind'] != kind:
                continue
            periods = variant['periods']
            matches = sum(c['matched'] for c in variant['context'])
            gap = sum((c['gap'] or 0)*c['matched'] for c in variant['context']) / matches if matches else None
            rows.append([variant['label'],sum(p['added'] for p in periods),sum(p['lost'] for p in periods),sum(p['fills'] for p in periods),
                         *(f"{p['net']-baseline[kind,p['block']]['net']:+.2f}" for p in periods),
                         ' / '.join(f"{p['dd']:.2f}%" for p in periods),matches,pct(gap)])
        out.append(table(['移除的条件','新增','消失','总成交','一期差值','二期差值','三期差值','各期最大回撤','可匹配次数','26 根对照差¹'],rows))
    out.append('<p><small>¹ 仅在恰缺该项时，取下一根开盘至第 26 根收盘的含成本收益，减去同股、同月、同一美东时刻原规则完整信号的均值。允许跨夜，剔除窗口末尾不足 26 根及无匹配项的记录。匹配可重复使用同一观察，收益窗口也可重叠。此列仅作描述，样本数不能当作独立试验次数。</small></p>')
    out.append('<p>回调转强的日线、小时趋势条件分别移除后，各期组合收益均变差。保护位低于信号收盘这一项移除后，三期交易完全相同，值得改成风险提示。下一根开盘若已跌过保护位，模拟器会跳过交易。原参数和工作台评分权重继续沿用。</p>')
    out.append(f'<h2>逐笔触发明细（{len(events)} 次）</h2><p>独立模拟列允许每条提醒单独持有，用于查看被已有持仓挡住的机会。单笔净收益、盈亏列仅计入原组合真实发生的模拟成交。所有时间均为美东时间。</p>')
    reasons = dict(stop='止损',gap_stop='跳空止损',target='止盈',time_limit='持有到期',end_of_sample='期末平仓')
    for kind in KINDS:
        for block in range(1,4):
            selected = sorted((e for e in events if e['kind']==kind and e['block']==block),key=lambda e:(e['time'],e['symbol']))
            out.append(f'<details><summary>{STRATEGIES[kind]} · 第 {block} 期 · {len(selected)} 次提醒</summary>')
            def stamp(value):
                return value[:16].replace('T',' ') if value else '—'
            rows = [[stamp(e['time']),e['symbol'],f"{e['price']:.2f}",f"{e['stop']:.2f}",f"{e['volume_ratio']:.2f}",e['status'],
                     stamp(e['entry']),stamp(e['exit']),reasons.get(e['reason'],'—'),pct(e['trade_return']),
                     f"{e['pnl']:+.2f}" if e['pnl'] is not None else '—',pct(e['independent'])] for e in selected]
            out.append(table(['信号收盘','股票','收盘价','保护位','量比','处理','入场','出场','出场原因','净收益','盈亏 USD','独立模拟净收益'], rows)+'</details>')
    out.append('</main></html>')
    (ROOT/'web'/'entry-signal-replay.html').write_text('\n'.join(out),encoding='utf8')
    print('跳过首小时', opening)


if __name__ == '__main__':
    render(load(DATA/'entry-full-session.json'))
