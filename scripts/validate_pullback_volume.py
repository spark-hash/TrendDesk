"""Frozen holdout for the pullback volume denominator. Run with --fetch to cache quotes."""
from collections import defaultdict, deque
from datetime import date, timedelta
import gzip
from hashlib import sha256
import json
from math import floor
from pathlib import Path
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.backtest import build_signals, expected_times, simulate, summary, validate_coverage
from app.market import bar_end
from app.provider import MoomooProvider
from scripts.replay_entry_factors import PARAMS

SYMBOLS = ('JPM', 'XOM', 'UNH', 'CAT', 'PG', 'WMT', 'DIS', 'CSCO')
WINDOWS = [('2023-07-03', '2023-12-29'), ('2024-01-02', '2024-06-28'), ('2024-07-01', '2024-12-31')]
START, END = WINDOWS[0][0], WINDOWS[-1][1]
CACHE = ROOT / 'data' / 'holdout-pullback-volume-2023-2024'
SEED, DRAWS = 27112026, 2000
SLEEVE = PARAMS['capital'] / len(SYMBOLS)


def fetch():
    CACHE.mkdir(exist_ok=True)
    provider = MoomooProvider()
    try:
        provider.connect(11111)
        for symbol in SYMBOLS:
            path = CACHE / (symbol + '.json.gz')
            if path.exists():
                continue
            frames = {}
            for tf, begin in [('1D','2022-08-01'), ('60m','2023-03-01'), ('15m','2023-05-01')]:
                frames[tf] = []
                while begin <= END:
                    last = min(date.fromisoformat(begin) + timedelta(days=180), date.fromisoformat(END))
                    for attempt in range(3):
                        try:
                            batch = provider.history(symbol, tf, begin, last.isoformat())
                            break
                        except RuntimeError as exc:
                            if attempt == 2 or not any(w in str(exc).lower() for w in ('频繁','频率','too frequent','frequency','超时','timeout')):
                                raise
                            time.sleep(30)
                    frames[tf].extend(batch)
                    begin = (last + timedelta(days=1)).isoformat()
                assert frames[tf] and len({b['time'] for b in frames[tf]}) == len(frames[tf])
            with gzip.open(path.with_suffix('.tmp'), 'wt', encoding='utf8') as stream:
                json.dump(frames, stream, allow_nan=False)
            path.with_suffix('.tmp').replace(path)
            print('cached', symbol, {tf:len(rows) for tf, rows in frames.items()}, flush=True)
    finally:
        provider.close()


def read_symbol(symbol):
    with gzip.open(CACHE / (symbol + '.json.gz'), 'rt', encoding='utf8') as stream:
        frames = json.load(stream)
    validate_coverage(frames, START, END)
    previous_volumes = defaultdict(lambda: deque(maxlen=20))
    signals = {}
    previous_hit = False
    comparable = 0

    def observe(bar, result):
        nonlocal previous_hit, comparable
        stamp = bar['time']
        past = previous_volumes[stamp[11:16]]
        valid = len(past) == 20 and sum(past) > 0 and result['ready'] and result['fresh']
        other_conditions = [c for c in result['conditions'] if c['group'] in ('共同条件', '回调转强')]
        hit = bool(valid and other_conditions and all(c['met'] for c in other_conditions)
                   and bar['volume'] >= 1.5 * sum(past) / 20)
        if START <= stamp[:10] <= END:
            comparable += int(valid)
            if hit and not previous_hit:
                signals[stamp] = dict(stop=result['stop'], signal_time=result['bar_close_time'])
        previous_hit = hit
        past.append(bar['volume'])

    original, evaluated = build_signals(frames, START, END, dict(volume_multiple=1.5, near_percent=.5), on_close=observe)
    bars = [b for b in frames['15m'] if START <= b['time'][:10] <= END]
    assert [b['time'] for b in bars] == expected_times(START, END)
    assert len(bars) == comparable == evaluated, (symbol, len(bars), comparable, evaluated)
    print('evaluated', symbol, len(bars), flush=True)
    return bars, original['pullback'], signals


def make_paths(bars, trades, symbol_index):
    index = {bar['time']:i for i, bar in enumerate(bars)}
    closes = np.array([bar['close'] for bar in bars])
    fee = PARAMS['fee_bps'] / 10000
    paths = []
    for trade in trades:
        left, right = index[trade['entry_time']], index[trade['exit_bar_time']]
        entry = trade['entry_price']
        cost = entry * (1 + fee)
        # Per-share liquidation value during the trade, then actual net exit proceeds.
        levels = closes[left:right+1] * (1-fee) - cost
        levels[-1] = trade['exit_price'] * (1-fee) - cost
        changes = np.diff(levels, prepend=0.)
        paths.append((symbol_index,left,changes,levels[-1],entry,cost,entry-trade['stop']))
    return paths


def replay_subset(paths, selected, n_bars):
    cash = [SLEEVE] * len(SYMBOLS)
    changes = np.zeros(n_bars)
    wins = 0
    invested_cost_bars = 0.
    for idx in selected:  # sorted by sleeve then entry time, as in simulate()
        symbol, start, path, net, entry, cost, risk = paths[idx]
        shares = floor(min(cash[symbol]*PARAMS['risk_percent']/100/risk, cash[symbol]/cost)*1e6)/1e6
        assert shares > 0
        changes[start:start+len(path)] += shares * path
        cash[symbol] += shares * net
        wins += net > 0
        invested_cost_bars += shares * entry * len(path)
    curve = PARAMS['capital'] + np.cumsum(changes)
    peaks = np.maximum.accumulate(np.maximum(curve, PARAMS['capital']))
    return dict(wins=int(wins), fills=len(selected), win=100*wins/len(selected) if len(selected) else None,
                net=float(100*(curve[-1]/PARAMS['capital']-1)), dd=float(100*np.max((peaks-curve)/peaks)),
                exposure=100*invested_cost_bars/(n_bars*PARAMS['capital']))


def study_window(stock_data, start, end, seed):
    paths = [[], []]
    counts = [0, 0]
    sums = [[], []]
    symbol_fills = {}
    for i, (symbol, (all_bars, original, slot)) in enumerate(stock_data.items()):
        bars = [b for b in all_bars if start <= b['time'][:10] <= end]
        symbol_fills[symbol] = []
        for rule, signals in enumerate([original,slot]):
            subset = {s:v for s,v in signals.items() if start <= s[:10] <= end}
            counts[rule] += len(subset)
            result = simulate(symbol, bars, subset, PARAMS, SLEEVE)
            paths[rule].extend(make_paths(bars, result['trades'], i))
            symbol_fills[symbol].append(len(result['trades']))
            sums[rule].append(result)
    n_bars = len(bars)
    groups = []
    for rule, sims in enumerate(sums):
        p = replay_subset(paths[rule], range(len(paths[rule])), n_bars)
        actual_curve = [{'equity':sum(point['equity'] for point in points)}
                        for points in zip(*(s['curve'] for s in sims), strict=True)]
        canonical = summary([t for s in sims for t in s['trades']],actual_curve,PARAMS['capital'])
        assert canonical['wins'] == p['wins'] and canonical['trades'] == p['fills']
        assert abs(canonical['return_pct']-p['net']) < 1e-8 and abs(canonical['max_drawdown_pct']-p['dd']) < 1e-8
        groups.append(dict(p,signals=counts[rule]))
    control, candidate = groups
    target = candidate['fills']
    report = dict(start=start,end=end,bars=n_bars*len(SYMBOLS),original=control,slot=candidate,symbol_fills=symbol_fills)
    if not 0 < target <= control['fills']:
        report['random_unavailable'] = 'No equal-size subset of original fills, or zero candidate fills'
        return report
    rng = np.random.default_rng(seed)
    draws = []
    for iteration in range(DRAWS):
        selected = np.sort(rng.choice(control['fills'],target,replace=False))
        draw = replay_subset(paths[0], selected, n_bars)
        if iteration == 0:
            # Independently rerun the production simulator on this exact random set.
            pool = [t for sim in sums[0] for t in sim['trades']]
            chosen = {(pool[idx]['symbol'],pool[idx]['signal_time']) for idx in selected}
            checks = []
            for symbol,(history,original,_) in stock_data.items():
                bars = [b for b in history if start <= b['time'][:10] <= end]
                kept = {s:v for s,v in original.items() if (symbol,v['signal_time']) in chosen}
                checks.append(simulate(symbol,bars,kept,PARAMS,SLEEVE))
            curve = [{'equity':sum(p['equity'] for p in tick)} for tick in zip(*(s['curve'] for s in checks),strict=True)]
            check = summary([t for sim in checks for t in sim['trades']],curve,PARAMS['capital'])
            assert (check['trades'], check['wins']) == (target,draw['wins'])
            assert abs(check['return_pct']-draw['net'])<1e-8 and abs(check['max_drawdown_pct']-draw['dd'])<1e-8
        draws.append(draw)
    assert all(d['fills']==target for d in draws)
    stats = {}
    for metric in ('win','net','dd','exposure'):
        values = np.array([d[metric] for d in draws])
        lo, middle, hi = np.percentile(values, [2.5,50,97.5]).tolist()
        stats[metric] = dict(median=middle,lo=lo,hi=hi)
        if metric != 'exposure':
            stats[metric]['strictly_beaten_pct'] = float(100*np.mean(values > candidate[metric] if metric=='dd' else values < candidate[metric]))
    report['random'] = stats
    # Sensitivity check: among the same-count draws retain those with closest capital-time usage.
    closest = sorted(draws, key=lambda d: abs(d['exposure']-candidate['exposure']))[:DRAWS//10]
    report['closest_exposure'] = {metric:float(np.median([d[metric] for d in closest]))
                                  for metric in ('win','net','dd','exposure')}
    report['closest_exposure']['range'] = [min(d['exposure'] for d in closest),max(d['exposure'] for d in closest)]
    return report


def write_report(results):
    lines = [
        '# 回调转强 · 独立样本量比验证',
        '',
        '测试范围为 2023-07-03 至 2024-12-31，标的为 ' + '、'.join(SYMBOLS) + '。使用 moomoo 前复权常规时段行情，含提前收市日。',
        '原量比用之前 20 根 15 分钟线的均量，新量比用之前 20 个有相同时刻数据的交易日均量，两者门槛均为 1.5 倍。比较区间每根都具有足够预热数据。',
        '每个策略从 10 万美元起步，八股资金等分。下一根开盘入场，单笔风险为对应股票资金的 1%，目标 2R，最多持有 130 根。双边分别计入单边手续费 2.5 基点和滑点 5 基点。',
        '主结果连续持仓跨半年。三个半年另外各从空仓开始并于期末平仓。净收益按组合权益计算，最大回撤按 15 分钟收盘净值计算。',
        '随机对照从原规则已成交交易中均匀、不放回地抽取，与新规则成交笔数完全相等。删除后空出的仓位保持现金。每条路径按剩余资金重新定仓。以下给出 2,000 次抽样的中位数及 2.5% 至 97.5% 分位数。',
    ]
    metrics = [('win','净胜率'),('net','组合净收益'),('dd','最大回撤'),('exposure','平均名义资金占用')]
    for w in results['windows']:
        orig, slot = w['original'], w['slot']
        lines.extend(['', '## ' + w['start'] + ' 至 ' + w['end'], '',
                      f"有效 K 线 {w['bars']:,} 根。原规则触发 {orig['signals']} 次、成交 {orig['fills']} 笔、盈利 {orig['wins']} 笔。同一时刻量比触发 {slot['signals']} 次、成交 {slot['fills']} 笔、盈利 {slot['wins']} 笔。", '',
                      '| 指标 | 原规则 | 同一时刻量比 | 随机对照中位数（中间 95%） | 新规则严格优于多少随机路径 |',
                      '|---|---:|---:|---:|---:|'])
        for key,label in metrics:
            d = w.get('random',{}).get(key)
            reference = f"{d['median']:.2f}%（{d['lo']:.2f}% 至 {d['hi']:.2f}%）" if d else '无等笔数对照'
            rank = f"{d['strictly_beaten_pct']:.1f}%" if d and 'strictly_beaten_pct' in d else '—'
            lines.append(f"| {label} | {orig[key]:.2f}% | {slot[key]:.2f}% | {reference} | {rank} |")
        if 'closest_exposure' in w:
            c = w['closest_exposure']
            lines.extend(['',f"取资金占用最接近的 200 条随机路径，资金占用范围 {c['range'][0]:.2f}% 至 {c['range'][1]:.2f}%，中位胜率 {c['win']:.2f}%，净收益 {c['net']:.2f}%，最大回撤 {c['dd']:.2f}%。"])
        lines.extend(['','各股票成交笔数（原规则 / 同一时刻量比）',
                      '，'.join(f'{s} {n[0]}/{n[1]}' for s,n in w['symbol_fills'].items()) + '。'])
    lines.extend(['','资金占用按每笔入场名义金额乘以持有根数，除以初始组合资金和区间根数估算。等笔数对照保留原始可成交交易池，无法同步匹配每笔的股票、行业、风险和入场时点。',
                  '分位范围描述这些历史交易的随机删单分布。该验证只覆盖八只选定股票和这一段历史。'])
    (CACHE/'回调转强量比验证.md').write_text('\n'.join(lines)+'\n',encoding='utf8')


def run():
    data = {symbol:read_symbol(symbol) for symbol in SYMBOLS}
    result = dict(symbols=SYMBOLS, draws=DRAWS, seed=SEED, params=PARAMS, threshold=1.5, windows=[])
    result['source_sha256'] = {s:sha256((CACHE/(s+'.json.gz')).read_bytes()).hexdigest() for s in SYMBOLS}
    for offset,(start,end) in enumerate([(START,END),*WINDOWS]):
        period = study_window(data,start,end,SEED+offset)
        result['windows'].append(period)
        print(start,end,period['original']['fills'],period['slot']['fills'],flush=True)
    out = CACHE/'results.json'
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    write_report(result)


if __name__ == '__main__':
    if '--fetch' in sys.argv:
        fetch()
    else:
        run()
