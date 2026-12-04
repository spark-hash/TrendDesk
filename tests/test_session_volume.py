from datetime import datetime, timedelta

from app.market import ET, bounds, calendar
from app.session_volume import volume_band, volume_reading


def test_band_boundaries_and_configured_threshold():
    assert [volume_band(r,1.5) for r in (.79999,.8,1.,1.49999,1.5)] == ['缩量','平量','平量','平量','放量']
    assert volume_band(1.5,2.)=='平量'


def test_volume_ai_uses_current_server_band_and_profile(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from app.advisor import Advisor
    from app.ai_context import AnalysisBackground
    from app.main import create_app
    from app.store import Store
    application=create_app(Store(tmp_path/'test.db'),False)
    reading=dict(date='2026-11-27',band='缩量',ratio=.7,status='预计缩量',threshold=1.5,
                 as_of='2026-11-27T11:00:00-05:00')
    monkeypatch.setattr(application.state.engine,'session_volume',lambda *args:reading)
    monkeypatch.setattr(Advisor,'status',lambda self:{'configured':True})
    monkeypatch.setattr(AnalysisBackground,'stock',lambda self,code:{})
    calls=[]
    def respond(self,context,profile,scope):
        calls.append((context['evidence'].copy(),profile,scope))
        return {'text':'成交比平时清淡。'}
    monkeypatch.setattr(Advisor,'advise',respond)
    params=dict(day=reading['date'],band='缩量',final='false',threshold=1.5,profile='deep')
    with TestClient(application,headers={'X-TrendDesk':'local'}) as client:
        url='/api/ai/session-volume/SPY'
        assert client.post(url,params=params).json()['volume_snapshot']['ratio']==.7
        assert client.post(url,params=params|{'band':'放量'}).status_code==409
        assert client.post(url,params=params|{'final':'true'}).status_code==409
        reading.update(band=None,status='等待新鲜常规盘成交量')
        assert client.post(url,params=params).status_code==409
    assert len(calls)==1 and calls[0][0]['band']=='缩量' and calls[0][1:]==('deep','study')


def history(day):
    daily, quarters = [], []
    for d in calendar().sessions_window(calendar().previous_session(day), -20):
        date = str(d.date())
        op, close = bounds(date)
        n = int((close-op).total_seconds()/900)
        daily.append(dict(time=date, volume=2000))
        # Half the volume trades during the first 15 minutes.
        for i in range(n):
            stamp = (op+timedelta(minutes=i*15)).astimezone(ET)
            quarters.append(dict(time=stamp.isoformat(), volume=1000 if not i else 1000/(n-1)))
    return daily, quarters


def test_volume_progress_excludes_today_and_pauses_on_stale_data():
    day='2026-11-25'
    daily, quarters = history(day)
    daily.append(dict(time=day, volume=999999))
    now = datetime.fromisoformat(day+'T09:45').replace(tzinfo=ET)
    q = dict(time=now.isoformat(), volume=1500)
    result=volume_reading(now,q,True,daily,quarters,[],1.5)
    assert result['estimate']==3000 and result['baseline']==2000 and result['ratio']==1.5
    assert result['status']=='预计放量'
    for stale in (volume_reading(now+timedelta(minutes=4),q,True,daily,quarters,[],1.5),
                  volume_reading(now,q,False,daily,quarters,[],1.5)):
        assert stale['estimate'] is None and stale['actual']==1500
    assert volume_reading(now,q,True,daily,quarters[:26],[],1.5)['estimate'] is None


def test_half_day_and_actual_close():
    day='2026-11-27'
    daily, quarters=history(day)
    opening, close=bounds(day)
    midpoint=(opening+(close-opening)/2).astimezone(ET)
    q=dict(time=midpoint.isoformat(),volume=1500)
    result=volume_reading(midpoint,q,True,daily,quarters,[],1.5)
    assert result['aligned'] and result['estimate']==round(1500/(.5+.5*12/25))
    incomplete=dict(time=day,volume=1500,observed_at=midpoint.isoformat())
    assert volume_reading(close,q,True,daily+[incomplete],quarters,[],1.5)['ratio'] is None
    final=dict(time=day,volume=3200,observed_at=close.isoformat())
    confirmed=volume_reading(close,q,False,daily+[final],quarters,[],1.5)
    assert confirmed['status']=='已收盘 · 放量' and confirmed['actual']==3200 and confirmed['estimate'] is None
    pre=volume_reading(opening-timedelta(seconds=1),q,True,daily,quarters,[],1.5)
    assert pre['actual'] is None and pre['estimate'] is None


def test_partial_prior_day_cannot_lower_volume_baseline():
    day='2026-11-25'
    daily,quarters=history(day)
    close=bounds(day)[1]
    final=dict(time=day,volume=2900,observed_at=close.isoformat())
    daily[-1].update(volume=200,observed_at=daily[-1]['time']+'T10:00:00-05:00')
    incomplete=volume_reading(close,None,False,daily+[final],quarters,[],1.5)
    assert incomplete['actual']==2900 and incomplete['baseline'] is None and incomplete['band'] is None
    daily[-1].update(volume=2000,observed_at=bounds(daily[-1]['time'])[1].isoformat())
    repaired=volume_reading(close,None,False,daily+[final],quarters,[],1.5)
    assert repaired['baseline']==2000 and repaired['ratio']==1.45 and repaired['band']=='平量'
