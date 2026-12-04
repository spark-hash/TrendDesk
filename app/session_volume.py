"""Regular-session volume and pace relative to the stock's own recent history."""
from datetime import timedelta
from itertools import groupby
from math import isfinite
from statistics import mean, median

from .market import ET, bounds, calendar, final_snapshot, parse_time

LOW_VOLUME_RATIO = 0.8


def volume_band(ratio, high):
    if ratio < LOW_VOLUME_RATIO:
        return '缩量'
    return '放量' if ratio >= high else '平量'


def valid_volume(value):
    return isinstance(value, (int, float)) and isfinite(value) and value >= 0


def buckets(rows, day, minutes):
    opening, closing = bounds(day)
    count = int((closing-opening).total_seconds()//(minutes*60))
    if len(rows) != count:
        return None
    if any(parse_time(row['time']) != opening+timedelta(minutes=minutes*i)
           or not valid_volume(row['volume']) for i, row in enumerate(rows)):
        return None
    return [row['volume'] for row in rows]


def volume_reading(now, quote, connected, daily, quarters, fives, threshold):
    day = str(now.astimezone(ET).date())
    session = bounds(day)
    out = dict(date=day, threshold=threshold, low_threshold=LOW_VOLUME_RATIO, band=None,
               actual=None, estimate=None, baseline=None, ratio=None)
    if not session:
        return dict(out, status='今日常规盘休市')
    opening, closing = session
    previous = calendar().sessions_window(calendar().previous_session(day), -20)
    days = {str(label.date()) for label in previous}
    volumes = {row['time'][:10]:row['volume'] for row in daily if row['time'][:10] in days
               and valid_volume(row['volume']) and final_snapshot(row,'1D')}
    if volumes.keys() == days and mean(volumes.values()) > 0:
        out['baseline'] = mean(volumes.values())
    if now < opening:
        return dict(out, status='等待常规盘开盘')
    stamp = parse_time(quote['time']) if quote and valid_volume(quote.get('volume')) else None
    if stamp and opening <= stamp <= min(now+timedelta(seconds=5), closing):
        out.update(actual=quote['volume'], as_of=stamp.isoformat())

    if now >= closing:
        last = daily[-1] if daily and daily[-1]['time'][:10] == day else {}
        if last.get('observed_at') and parse_time(last['observed_at']) >= closing and valid_volume(last['volume']):
            actual, source = last['volume'], '收盘日线'
        else:
            complete = buckets([b for b in fives if b['time'][:10] == day], day, 5)
            if complete is None:
                return dict(out, status='等待常规盘收盘量确认')
            actual, source = sum(complete), '完整的已收盘 5 分钟线合计'
        out.update(actual=actual, as_of=closing.astimezone(ET).isoformat(), source=source, final=True)
    else:
        if out['actual'] is None or not connected or (now-stamp).total_seconds() > 120:
            return dict(out, status='等待新鲜常规盘成交量')
        if stamp-opening < timedelta(minutes=5):
            return dict(out, status='开盘前 5 分钟仅显示累计量')
        if not out['baseline']:
            return dict(out, status='前 20 个交易日的日均量数据不足')
        progress = min(1., (stamp-opening)/(closing-opening))
        fractions = []
        same_length = []
        for label, group in groupby(quarters, key=lambda b: b['time'][:10]):
            if label not in days:
                continue
            vols = buckets(list(group), label, 15)
            if not vols or sum(vols) <= 0:
                continue
            position = progress*len(vols)
            slot = min(int(position), len(vols)-1)
            fraction = (sum(vols[:slot])+vols[slot]*(position-slot))/sum(vols)
            fractions.append(fraction)
            if bounds(label)[1]-bounds(label)[0] == closing-opening:
                same_length.append(fraction)
        aligned = len(same_length) < 5
        sample = fractions if aligned else same_length
        if len(sample) < 5 or median(sample) <= 0:
            return dict(out, status='历史日内成交节奏样本不足')
        out.update(estimate=round(out['actual']/median(sample)), samples=len(sample),
                   aligned=aligned, fraction=median(sample))
    if not out['baseline']:
        return dict(out, status='已收盘 · 日均量数据不足')
    out['ratio'] = (out['actual'] if out.get('final') else out['estimate'])/out['baseline']
    band = volume_band(out['ratio'], threshold)
    return dict(out, band=band, status=('已收盘 · ' if out.get('final') else '预计')+band)
