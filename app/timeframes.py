"""Build research candles from complete regular-session source bars."""
from datetime import timedelta
from itertools import groupby

from .market import ET, MINUTES, TIME_LABELS, bar_end, bounds, calendar, completed, final_snapshot, parse_time

SOURCES = {'1W':'1D', '4h':'60m', '30m':'15m'}


def combine(rows, stamp):
    return {'time':stamp, 'open':rows[0]['open'], 'close':rows[-1]['close'],
            'high':max(b['high'] for b in rows), 'low':min(b['low'] for b in rows),
            'volume':sum(b['volume'] for b in rows)}


def weekly(daily):
    def monday(bar):
        day = parse_time(bar['time']).date()
        return day - timedelta(days=day.weekday())

    result = []
    for start, group in groupby(daily, monday):
        rows = list(group)
        sessions = calendar().sessions_in_range(start,start+timedelta(days=4))
        if [b['time'][:10] for b in rows] == [s.date().isoformat() for s in sessions]:
            result.append(combine(rows, rows[-1]['time']))
    return result


def session_candles(bars, tf):
    step = timedelta(minutes=MINUTES[tf])
    child_step = timedelta(minutes=MINUTES[SOURCES[tf]])

    def bucket(bar):
        stamp = parse_time(bar['time'])
        opening = bounds(stamp.astimezone(ET).date().isoformat())[0]
        return opening + ((stamp-opening)//step)*step

    result = []
    for start, group in groupby(bars, bucket):
        rows = list(group)
        end = min(start+step, bounds(start.astimezone(ET).date().isoformat())[1])
        expected = start
        for row in rows:
            if parse_time(row['time']) != expected: break
            expected += child_step
        else:
            if expected >= end:
                result.append(combine(rows, start.astimezone(ET).isoformat()))
    return result


def derive(tf, bars):
    if tf=='1W': return weekly(bars)
    if tf in SOURCES: return session_candles(bars,tf)
    return bars


def developing_candle(tf, rows, now):
    """Chart-only aggregate. Require every child from the opening of the bucket."""
    if not rows:
        return None
    latest=parse_time(rows[-1]['time']).astimezone(ET)
    day=latest.date()
    if tf in ('30m','4h'):
        opening,closing=bounds(day.isoformat())
        width=timedelta(minutes=MINUTES[tf])
        step=timedelta(minutes=MINUTES[SOURCES[tf]])
        start=opening+((latest-opening)//width)*width
        end=min(start+width,closing)
        if not start<=now<end+timedelta(seconds=3):
            return None
        children=[b for b in rows if start<=parse_time(b['time'])<end]
        if any(parse_time(b['time'])!=start+i*step for i,b in enumerate(children)):
            return None
        stamp=start.astimezone(ET).isoformat()
    else:
        start=day-timedelta(days=day.weekday()) if tf=='1W' else day.replace(day=1)
        dates=calendar().sessions_in_range(start,day)
        children=[b for b in rows if b['time'][:10]>=start.isoformat()]
        if any(now>=bar_end(b,'1D') and not final_snapshot(b,'1D') for b in children):
            return None
        if [b['time'][:10] for b in children]!=[d.date().isoformat() for d in dates]:
            return None
        next_day=calendar().next_session(day).date()
        final=(day.isocalendar()[:2]!=next_day.isocalendar()[:2] if tf=='1W' else day.month!=next_day.month)
        stamp=children[-1]['time']
        if final and now>=bounds(day.isoformat())[1]+timedelta(seconds=3):
            return dict(combine(children,stamp),complete=True)
    return dict(combine(children,stamp),complete=False)


def closed_frames(read, now):
    base = {tf:completed(read(tf),tf,now) for tf in TIME_LABELS if tf not in SOURCES}
    return {tf:derive(tf,base[SOURCES.get(tf,tf)]) for tf in TIME_LABELS}
