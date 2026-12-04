"""Early reversal evidence. Every observation uses the same trailing 82 bars in live and replay."""
from math import isfinite

from .analysis import atr
from .market_studies import ema, wilder_rsi
from .technicals import pivots


def bottom_pattern(rows, unit, floor):
    bar, yesterday = rows[-1], rows[-2]
    previous_floor = min(rows[-17:-4], key=lambda b: b['low'])
    ref = floor['low']
    distance = bar['low'] - ref
    if (yesterday['low'] < previous_floor['low'] < yesterday['close'] and
            bar['low'] >= previous_floor['low'] and bar['close'] > yesterday['close']):
        points, label = 25, '收回后次日守住并上涨'
        floor = previous_floor
    elif bar['close'] < ref:
        points, label = 0, '收盘跌破前低'
    elif bar['close'] == ref:
        points, label = 0, '收盘落在前低'
    elif distance < 0:
        points, label = 15, '盘中跌破前低后收回'
    elif not (bar['close'] > bar['open'] and 0 < bar['volume'] < floor['volume']):
        points, label = 0, '未见缩量收阳'
    elif distance <= min(.25*unit, .01*ref):
        points, label = 20, '二次探底，低点基本持平'
    elif distance <= min(.75*unit, .03*ref):
        points, label = 25, '缩量回踩，低点抬高'
    else:
        points, label = 0, '低点远离前低'
    return dict(label=label, research_points=points, reference=floor['low'], date=floor['time'][:10],
                low=bar['low'], close=bar['close'])


def lower_wick_detail(bar, wick, volume_ratio, range_ratio):
    span = bar['high'] - bar['low']
    close_position = (bar['close'] - bar['low']) / span if span else 0
    def part(label, value, rule, fraction, limit):
        return dict(label=label, value=value, rule=rule, points=limit*max(0,min(1,fraction)), limit=limit)
    parts = [
        part('成交量', f'{volume_ratio:.2f} 倍', '前20日均量的1至1.5倍线性计分', (volume_ratio-1)/.5, 10),
        part('下影长度', f'占振幅 {wick:.1%}', '占比达到50%得满分', wick/.5, 7),
        part('当日振幅', f'{range_ratio:.2f} ATR', '达到前14日平均真实波幅得满分', range_ratio, 4),
        part('收盘位置', f'日内区间 {close_position:.1%}', '收在最低处得0分，最高处得满分', close_position, 4),
    ]
    missing = [name for name, ok in [('下影至少25%',wick>=.25),('量比至少1倍',volume_ratio>=1),
                                      ('振幅至少0.6 ATR',range_ratio>=.6)] if not ok]
    return dict(points=0 if missing else sum(p['points'] for p in parts), limit=25, parts=parts, missing=missing)


def warning_reading(rows, top):
    field, sign = ('high', 1) if top else ('low', -1)
    extreme = max if top else min
    unavailable = dict(score=None, triggered=False, factors=[], reference=None)
    if len(rows) != 82 or any(
        any(not isinstance(b.get(k), (int, float)) or not isfinite(b[k])
            for k in ('open', 'high', 'low', 'close', 'volume'))
        or not 0 < b['low'] <= min(b['open'], b['close']) <= max(b['open'], b['close']) <= b['high']
        or b['volume'] < 0 for b in rows
    ):
        return unavailable
    bar = rows[-1]
    closes = [b['close'] for b in rows]
    unit = atr(rows[:-1])
    volume = sum(b['volume'] for b in rows[-21:-1]) / 20
    if not unit or not volume:
        return unavailable
    # Use each session's own preceding average, including the current session's
    # intraday extreme. A wick can precede the first downward/upward close.
    stretch = max(sign * (rows[i][field] - sum(closes[i-20:i]) / 20)
                  for i in range(len(rows)-5, len(rows))) / unit
    span = bar['high'] - bar['low']
    wick = (bar['high'] - max(bar['open'], bar['close']) if top else
            min(bar['open'], bar['close']) - bar['low']) / span if span else 0
    relative_volume = bar['volume'] / volume
    rejection = wick >= .35 and relative_volume >= 1.5 and span >= unit
    if top:
        prior = max(b['high'] for b in rows[-11:-1])
        structure = bar['high'] > prior and bar['close'] < prior
        title = '冲破前高后收盘失守'
        structure_detail = f'当日最高 {bar["high"]:.2f}，此前10日高点 {prior:.2f}，收盘 {bar["close"]:.2f}。'
    else:
        trough = min(rows[-16:-3], key=lambda b: b['low'])
        prior = trough['low']
        structure = (abs(bar['low'] - prior) <= .75 * unit and bar['close'] > prior
                     and bar['close'] > bar['open'] and 0 < bar['volume'] < trough['volume'])
        title = '前低附近缩量收阳'
        structure_detail = (f'前低 {prior:.2f}（{trough["time"][:10]}），今日低点 {bar["low"]:.2f}，'
                            f'容差 {unit*.75:.2f}，需收阳、收在前低上方且成交量低于前次探底。')
    points = pivots(rows[-32:], field)
    momentum = False
    momentum_detail = '最近两处同侧拐点需相隔至少3日，最新拐点须在近5日内且已经过两日确认。'
    if len(points) >= 2 and points[-1] - points[-2] >= 3 and 31-points[-1] <= 5:
        a, b = (len(rows)-32+i for i in points[-2:])
        rsi = wilder_rsi(closes)
        fast, slow = ema(closes, 12), ema(closes, 26)
        dif_a, dif_b = fast[a]-slow[a], fast[b]-slow[b]
        momentum = (sign*(rows[b][field]-rows[a][field]) > 0 and
                    (sign*(rsi[b]-rsi[a]) < 0 or sign*(dif_b-dif_a) < 0))
        momentum_detail = (f'{rows[a]["time"][:10]} 至 {rows[b]["time"][:10]}，价格 '
                           f'{rows[a][field]:.2f} → {rows[b][field]:.2f}，RSI {rsi[a]:.1f} → {rsi[b]:.1f}，'
                           f'MACD 快慢线差 {dif_a:.2f} → {dif_b:.2f}。')
    factors = [
        dict(title='最近涨幅偏大' if top else '最近跌幅偏大', passed=stretch >= 2,
             value=f'近5日极值距各自前20日均价最多 {stretch:.1f} 倍日均波幅，门槛为2倍。'),
        dict(title=title, passed=structure, value=structure_detail),
        dict(title='放量长上影' if top else '放量长下影', passed=rejection,
             value=f'影线占 {wick:.0%}（至少35%），量为前20日均量的 {relative_volume:.2f} 倍（至少1.5倍），当日振幅须达到前14日均幅。'),
        dict(title='动能背离', passed=momentum, value=momentum_detail),
    ]
    score = 25 * sum(f['passed'] for f in factors)
    result = dict(score=score, triggered=score >= 50 and (structure or rejection),
                  reference=extreme(b[field] for b in rows[-5:]), factors=factors)
    if not top:
        result['pattern'] = bottom_pattern(rows, unit, trough)
        result['wick_detail'] = lower_wick_detail(bar, wick, relative_volume, span/unit)
    return result


def watch_outcome(top, close, reference, level, elapsed):
    if (close > reference if top else close < reference):
        return '已越过参考价'
    if level:
        return '已获趋势确认'
    if elapsed >= 20:
        return '20日到期'
    return None


class TurnEpisode:
    """One directional watch, with a fixed reference and at most 20 follow-up sessions."""
    def __init__(self, top):
        self.top = top
        self.watch = None
        self.confirmation = None
        self.previous_warning = False

    def step(self, day, close, warning, level, index):
        started = False
        if self.watch and self.watch['state'] == '观察中':
            resolved = watch_outcome(self.top, close, self.watch['reference'], level, index-self.watch['index'])
            if resolved:
                self.watch['state'] = resolved
                self.watch['resolved'] = day
        if warning['triggered'] and not self.previous_warning and not (self.watch and self.watch['state']=='观察中'):
            self.watch = dict(date=day, price=close, index=index, truncated=index==0, reference=warning['reference'],
                              state='趋势已确认' if level else '观察中')
            started = True
        self.previous_warning = warning['triggered']
        if level and self.confirmation is None:
            self.confirmation = dict(date=day, price=close, truncated=index==0)
        elif not level:
            self.confirmation = None
        return started
