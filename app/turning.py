"""Daily price/volume reversal evidence for an ETF or an individual US equity."""
from math import fsum, isfinite
from .market import ET, calendar, completed, expected_last_close, parse_time
from .turn_warnings import TurnEpisode, warning_reading

METHOD = ('最近20日极值与截至该日的63日反向极值之间至少相差5%，才进入观察。'
          '每项20分。从极值反向移动至少3%且达到40分为初步信号；'
          '同时突破此前10日收盘边界且达到80分为较强信号。以收盘价检验，成交量取常规时段。')


def turning_reading(rows, top):
    """rows must be the continuous 82-session window ending on the observation date."""
    if len(rows)!=82:
        raise ValueError('需要连续82个交易日')
    c=[b['close'] for b in rows]
    v=[b['volume'] for b in rows[-5:]]
    last=c[-1]
    extreme=(max if top else min)(c[-20:])
    pivot=max(i for i in range(62,82) if c[i]==extreme)
    anchor=(min if top else max)(c[pivot-62:pivot+1])
    swing=(extreme/anchor-1)*(1 if top else -1)
    reversal=(last/extreme-1)*(-1 if top else 1)
    moved=last<=extreme*.97 if top else last>=extreme*1.03
    active=extreme>=anchor*1.05 if top else extreme<=anchor*.95
    avg=fsum(c[-20:])/20
    old_avg=fsum(c[-25:-5])/20
    boundary=(min if top else max)(c[-11:-1])
    beyond=last<boundary if top else last>boundary
    volume=fsum(v)
    direction=-1 if top else 1
    directional_volume=fsum(q for prior,cur,q in zip(c[-6:-1],c[-5:],v) if (cur-prior)*direction>0)
    ratio=directional_volume/volume if volume>0 else None
    factors=[]
    def add(title,rule,value,passed):
        factors.append(dict(title=title,rule=rule,value=value,passed=passed,points=None if passed is None else 20*int(passed)))
    add('高位回落' if top else '低位反弹','较近20日极值反向移动至少3%',f'{reversal*100:.2f}%',moved)
    add('跌破均线' if top else '收复均线','收盘低于MA20' if top else '收盘高于MA20',
        f'收盘 {last:.2f} / MA20 {avg:.2f}',(last-avg)*direction>0)
    add('跌破支撑' if top else '突破阻力','跌破此前10日最低收盘' if top else '超过此前10日最高收盘',
        f'收盘 {last:.2f} / 边界 {boundary:.2f}',beyond)
    add('均线转弱' if top else '均线转强','MA20低于5日前' if top else 'MA20高于5日前',
        f'当前 {avg:.2f} / 5日前 {old_avg:.2f}',(avg-old_avg)*direction>0)
    add('下跌日量占比' if top else '上涨日量占比','近5日同方向交易日成交量占比至少60%',
        f'{ratio:.1%}' if ratio is not None else '缺少有效成交量',ratio>=.60 if ratio is not None else None)
    score=sum(f['points'] or 0 for f in factors) if active and ratio is not None else None
    level=0
    if not active: stage='未触发前期涨幅门槛' if top else '未触发前期跌幅门槛'
    elif score is None: stage='成交量数据不足'
    elif pivot==81: stage='仍在测试高位' if top else '仍在测试低位'
    elif moved and beyond and score>=80:
        level=2
        stage='见顶证据较强' if top else '见底证据较强'
    elif moved and score>=40:
        level=1
        stage='初步转弱' if top else '初步企稳'
    else: stage='转弱证据不足' if top else '企稳证据不足'
    return dict(side='top' if top else 'bottom',stage=stage,level=level,score=score,active=active,
                close=last,pivot=extreme,pivot_date=rows[pivot]['time'][:10],swing_pct=100*swing,factors=factors)


def latest_turns(symbol,bars,now,market=False):
    end=expected_last_close('1D',now).astimezone(ET).date()
    days=[s.date().isoformat() for s in calendar().sessions_window(str(end),-360)]
    available={parse_time(b['time']).astimezone(ET).date().isoformat():b for b in completed(bars[-361:],'1D',now)}
    result=dict(symbol=symbol,date=end.isoformat(),model='日线顶底预警 v1 / 趋势确认 v1',
                method='预警按波动幅度、价格结构、放量影线、动能背离四组计分，每组25分。至少两组成立，'
                       '且包含价格结构或放量影线才触发。RSI 和 MACD 背离合计最多25分。'
                       '最多观察20个交易日，期间以收盘越过触发时近5日的高低点判定预警失效。'
                       '趋势确认沿用原五项规则。'+METHOD+' 两种分数都只代表规则满足程度。',readings=[])
    if any(d not in available for d in days[-82:]):
        return dict(result,error='最近82个交易日的完整日线尚未同步。')
    rows=[]
    for d in reversed(days):
        b=available.get(d)
        if not b or not isfinite(b['close']) or b['close']<=0 or not isfinite(b['volume']) or b['volume']<0:
            break
        rows.append(b)
    rows.reverse()
    if len(rows)<82:
        return dict(result,error='价格或成交量无效，暂缺评分。')
    for top in ((True,) if market else (True,False)):
        episode=TurnEpisode(top)
        for i in range(81,len(rows)):
            window=rows[i-81:i+1]
            reading=turning_reading(window,top)
            warning=warning_reading(window,top)
            episode.step(rows[i]['time'][:10],rows[i]['close'],warning,reading['level'],i-81)
        price=rows[-1]['close']
        def origin(item):
            if item is None: return None
            return {k:v for k,v in item.items() if k!='index'} | dict(change_pct=(price/item['price']-1)*100)
        boundary=(max if top else min)(b['close'] for b in rows[-6:-1])
        reading.update(warning=warning, last_warning=origin(episode.watch), confirmation=origin(episode.confirmation),
                       local_boundary=boundary,local_recovery=price>boundary if top else price<boundary)
        result['readings'].append(reading)
    return result
