from datetime import date, timedelta

from app.market_difficulty import difficulty_reading, measurements


def row(day, close=100, breadth=70, vix=15):
    return dict(day=str(day), price=[close]*4, features={'广度MA50%': breadth, 'VIX': vix})


def test_period_prefix_prior_close_and_ties():
    monday = date(2023, 1, 2)
    records = []
    for week in range(13):
        start = monday + timedelta(weeks=week)
        records.extend([row(start), row(start+timedelta(days=1))])
        if week < 12:
            # Historical midweek crash is beyond the current Tuesday cutoff.
            records.extend([row(start+timedelta(days=2), 50, 5, 90), row(start+timedelta(days=3))])
    end = date.fromisoformat(records[-1]['day'])
    current = difficulty_reading(records, end, str(end))['periods'][0]
    assert (current['sessions'], current['samples'], current['score'], current['percentile']) == (2, 11, 50, 50)
    records[-2:] = [row(end-timedelta(days=1), 80, 10, 45), row(end, 85, 10, 45)]
    harder = difficulty_reading(records, end, str(end))['periods'][0]
    assert harder['score'] == harder['percentile'] == 100
    assert harder['factors'][0]['value'] == 20
    assert difficulty_reading(records+[row(end+timedelta(days=1), 20)], end, str(end))['periods'][0] == harder


def test_calendar_rollover_and_missing_observations():
    records = [row(date(2026, 12, 31))]
    view = difficulty_reading(records, date(2027, 1, 1), '2026-12-31')
    assert not view['stale']
    assert all(p['score'] is None and p['sessions'] == 0 for p in view['periods'][1:])
    assert difficulty_reading(records, date(2027, 1, 5), '2027-01-04')['stale']
    assert measurements([row('2026-04-01', vix=None)], 100) is None
    assert measurements([row('2026-04-01', breadth=None)], 100) is None
