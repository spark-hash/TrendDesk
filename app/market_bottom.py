"""Daily US equity bottoming evidence, scored from completed observations only."""
from math import isfinite
from statistics import mean

from .market import ET, calendar, completed, expected_last_close, parse_time


def bottom_reading(bars, indicators, now):
    end = expected_last_close('1D', now).astimezone(ET).date()
    sessions = calendar().sessions_window(str(end), -82)
    days = [s.date().isoformat() for s in sessions][-82:]
    prices = {parse_time(b['time']).astimezone(ET).date().isoformat(): b['close']
              for b in completed(bars, '1D', now) if isfinite(b['close']) and b['close'] > 0}
    result = dict(model='美股筑底规则 v1', benchmark='SPY', expected_date=end.isoformat(),
                  date=max(prices, default=None), stage='价格数据不足', grade=0, score=None,
                  factors=[], coverage=0, setup=None,
                  method='取近20个交易日的最低收盘，与截至低点日的63日最高收盘比较。回撤达到5%后启动评分。'
                         '五项条件各20分。最新收盘仍处于低点时优先标记测试低点；反弹至少3%且达到40分为初步企稳；'
                         '反弹至少3%、突破前10日最高收盘且达到80分为反转证据较强。'
                         '宏观数据最多允许滞后两个交易日，缺项以可能分数范围表示。阈值为经验设定，尚未经历史胜率校准。',
                  note='需要截至最近收盘的连续 82 个交易日 SPY 日线，请检查 moomoo 行情同步。')
    if len(days) < 82 or any(d not in prices for d in days):
        return result
    close = [prices[d] for d in days]
    last = close[-1]
    low = min(close[-20:])
    low_i = max(i for i in range(62, 82) if close[i] == low)
    peak_i = max(range(low_i-62, low_i+1), key=lambda i:close[i])
    loss = 100*(1-low/close[peak_i])
    rebound = 100*(last/low-1)
    avg = mean(close[-20:])
    resistance = max(close[-11:-1])
    setup = dict(peak=round(close[peak_i],2), peak_date=days[peak_i], low=round(low,2),
                 low_date=days[low_i], drawdown=round(loss,2), close=round(last,2), active=low<=close[peak_i]*.95)
    rows = result['factors']
    def add(title, rule, value, day, passed, source, url=None):
        rows.append(dict(title=title, rule=rule, value=value, date=day, passed=passed,
                         points=None if passed is None else 20*int(passed), weight=20, source=source, url=url))
    day = days[-1]
    add('低点反弹','收盘较近20日最低收盘反弹至少3%',f'{rebound:+.2f}%',day,last>=low*1.03,'moomoo · SPY')
    add('收复均线','收盘高于20日收盘均线',f'收盘 {last:.2f} / 均线 {avg:.2f}',day,last>avg,'moomoo · SPY')
    add('突破近期阻力','收盘超过此前10个交易日最高收盘',f'收盘 {last:.2f} / 阻力 {resistance:.2f}',day,last>resistance,'moomoo · SPY')
    for code,title,rule in [('VIXCLS','波动降温','VIX 较近10期峰值回落至少15%'),
                            ('BAMLH0A0HYM2','信用压力缓和','高收益债利差较近10期峰值收窄至少0.20个百分点')]:
        metric=next((m for m in indicators if m.get('code')==code),{})
        observed=metric.get('date')
        passed=None
        value='缺少近期数据'
        peak=metric.get('peak10')
        if peak is not None:
            latest=metric['value']
            unit='点' if code=='VIXCLS' else '个百分点'
            value=f'峰值 {peak:.2f} / 最新 {latest:.2f} {unit}'
            if code=='VIXCLS' and peak>0:
                value+=f' · 自峰值回落 {100*(1-latest/peak):.2f}%'
            elif code=='BAMLH0A0HYM2':
                value+=f' · 自峰值收窄 {peak-latest:.2f} 个百分点'
            if not metric.get('stale') and observed and days[-3]<=observed<=day:
                passed=(latest<=peak*.85 and peak>0) if code=='VIXCLS' else latest<=round(peak-.20,3)
            else:
                value+=' · 缓存或日期不适用'
        add(title,rule,value,observed,passed,'FRED · '+code,'https://fred.stlouisfed.org/series/'+code)
    coverage=sum(row['weight'] for row in rows if row['passed'] is not None)
    result.update(setup=setup,coverage=coverage)
    if not setup['active']:
        result.update(stage='近期未触发回撤门槛',note='近20日低点相对其此前63日窗口高点回撤不足5%，暂不启动筑底评分。')
        return result
    earned=sum(row['points'] or 0 for row in rows)
    result.update(score=earned if coverage==100 else None, score_range=[earned,earned+100-coverage],
                  note=f'后续收盘若低于本次观察低点 {low:.2f}，需按新低重新评估。')
    if coverage<100:
        result.update(stage='等待跨市场数据')
    elif low_i==81:
        result.update(stage='仍在测试低点',grade=-2)
    elif earned>=80 and last>resistance and last>=low*1.03:
        result.update(stage='反转证据较强',grade=2)
    elif earned>=40 and last>=low*1.03:
        result.update(stage='初步企稳',grade=1)
    else:
        result.update(stage='企稳证据不足',grade=-1)
    return result
