from datetime import datetime

from app import main
from app.market import ET
from app.store import Store


def test_daily_average_history_excludes_missing_sessions_and_intraday_snapshots(tmp_path, monkeypatch):
    store = Store(tmp_path / 'ma.db')
    app = main.create_app(store, run_worker=False)
    route = next(r.endpoint for r in app.routes if r.path == '/api/daily-averages/{code}')
    monkeypatch.setattr(main, 'now_utc', lambda: datetime(2024, 7, 5, 18, tzinfo=ET))
    def row(day):
        return dict(time=day+'T00:00:00-04:00', open=100, high=103, low=99, close=101)
    store.put_bars('SPY', '1D', [row('2024-06-28'), row('2024-07-02'), row('2024-07-03'),
                                  row('2024-07-05') | {'observed_at':'2024-07-05T12:00:00-04:00'}])
    snapshot = route('SPY')
    assert snapshot['expected'] == '2024-07-05'
    assert [r[0] for r in snapshot['rows']] == ['2024-07-02', '2024-07-03']
    store.put_bars('SPY', '1D', [row('2024-07-05') | {'observed_at':'2024-07-05T16:00:05-04:00'}])
    assert route('SPY')['rows'][-1] == ['2024-07-05', 103, 99, 101, 100]
