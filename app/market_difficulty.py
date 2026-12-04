"""Describe the long-side market environment using comparable calendar-period prefixes."""
from bisect import bisect_left, bisect_right
from datetime import date, timedelta
from itertools import groupby
from math import isfinite


PERIODS = ('本周', '本月', '本季度', '本年')
FACTORS = (('SPY 最大收盘回撤', '%', 40), ('未站上 50 日均线的成分股均占比', '%', 35),
           ('平均 VIX', '点', 25))
MIN_HISTORY = 10


def period_start(day, period):
    if period == '本周':
        return day - timedelta(days=day.weekday())
    month = day.month if period == '本月' else (day.month-1)//3*3+1 if period == '本季度' else 1
    return day.replace(month=month, day=1)


def measurements(days, previous_close):
    peak = previous_close
    drawdown = 0.
    breadth, volatility = [], []
    for row in days:
        close = row['price'][3]
        if close is None or not isfinite(close) or close <= 0:
            return None
        peak = max(peak, close)
        drawdown = max(drawdown, 100*(1-close/peak))
        share = row['features'].get('广度MA50%')
        vix = row['features'].get('VIX')
        if share is not None and 0 <= share <= 100:
            breadth.append(100-share)
        if vix is not None and isfinite(vix) and vix > 0:
            volatility.append(vix)
    if min(len(breadth), len(volatility)) < .9*len(days):
        return None
    return (drawdown, sum(breadth)/len(breadth), sum(volatility)/len(volatility))


def percentile(ordered, value):
    return 50*(bisect_left(ordered, value)+bisect_right(ordered, value))/len(ordered)


def period_reading(dated, today, period):
    groups = [(start, [row for _, row in items]) for start, items in
              groupby(dated, key=lambda item: period_start(item[0], period))]
    result = dict(period=period, start=str(period_start(today, period)), sessions=0, samples=0,
                  score=None, percentile=None)
    if not groups or groups[-1][0] != period_start(today, period):
        return dict(result, reason='本期尚无已同步的收盘数据')
    current = groups[-1][1]
    n = result['sessions'] = len(current)
    past = []
    current_values = None
    for i in range(1, len(groups)):
        start, rows = groups[i]
        if len(rows) < n:
            continue
        previous = groups[i-1][1][-1]['price'][3]
        if previous is None or not isfinite(previous) or previous <= 0:
            continue
        values = measurements(rows[:n], previous)
        if i == len(groups)-1:
            current_values = values
        elif values is not None:
            past.append((start, values))
    result['samples'] = len(past)
    if past:
        result.update(history_start=str(past[0][0]), history_end=str(past[-1][0]))
    if current_values is None:
        return dict(result, reason='本期行情或指标覆盖不足')
    if len(past) < MIN_HISTORY:
        return dict(result, reason='同进度的有效历史样本不足 10 期')

    columns = [sorted(values[j] for _, values in past) for j in range(len(FACTORS))]
    def score(values):
        return sum(percentile(col, value)*weight/100 for col, value, (_, _, weight)
                   in zip(columns, values, FACTORS))

    current_score = score(current_values)
    history = sorted(score(values) for _, values in past)
    factors = [dict(label=label, unit=unit, weight=weight, value=round(value, 2),
                    percentile=round(percentile(col, value), 1))
               for (label, unit, weight), value, col in zip(FACTORS, current_values, columns)]
    return dict(result, score=round(current_score, 1), percentile=round(percentile(history, current_score), 1),
                factors=factors)


def difficulty_reading(records, today, expected):
    dated = [(date.fromisoformat(r['day']), r) for r in records if r['day'] <= expected]
    latest = dated[-1][1]['day'] if dated else None
    return dict(date=latest, expected=expected, stale=latest != expected,
                periods=[period_reading(dated, today, p) for p in PERIODS])
