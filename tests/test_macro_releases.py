from datetime import datetime, timezone
from copy import deepcopy

import httpx
import pytest

from app import macro_releases as releases
from app.store import Store


def calendar(day='Friday December 04, 2026', clock='7:30 am'):
    return f'<table><tr><td><span>{day}</span> Updated</td></tr><tr><td>{clock}</td><td><a href="/release?rid=50">Employment Situation</a></td></tr></table>'


def test_calendar_central_time_dst_and_no_invented_time():
    assert releases.calendar_events(calendar(),50)[0]['at']=='2026-12-04T08:30:00-05:00'
    assert releases.calendar_events(calendar('Friday June 05, 2026'),50)[0]['at']=='2026-06-05T08:30:00-04:00'
    with pytest.raises(ValueError): releases.calendar_events(calendar(clock=''),50)
    with pytest.raises(ValueError): releases.calendar_events(calendar(),10)


def test_nonfarm_values_and_prior_two_month_revisions():
    before={'2026-08-01':159068.,'2026-09-01':159128.,'2026-10-01':159293.}
    after={'2026-08-01':159068.,'2026-09-01':159071.,'2026-10-01':159215.,'2026-11-01':159209.}
    row=releases.metric_row(releases.GROUPS['employment']['metrics'][0],'2026-11-01','month',before,after)
    assert (row['actual'],row['previous'],row['revised_previous'])==(-.6,16.5,14.4)
    assert row['revision_status']=='revised' and row['previous_period']=='2026-10-01'
    assert row['revisions']==[{'period':'2026-10-01','before':16.5,'after':14.4},
                              {'period':'2026-09-01','before':6.,'after':.3}]


def test_missing_calendar_period_is_never_replaced_with_adjacent_observation():
    points={'2025-09-01':100.,'2025-11-01':103.,'2026-10-01':104.}
    row=releases.metric_row(('CPI同比','CPIAUCNS','yoy','%',1),'2026-10-01','month',{},points)
    assert row['actual'] is None and '基期' in row['actual_note']
    assert row['revision_status']=='unavailable'
    assert releases.value_at(points,'2025-11-01','mom') is None


def test_gdp_same_quarter_previous_estimate_is_separate_from_prior_quarter():
    before={'2026-01-01':100.,'2026-04-01':101.,'2026-07-01':102.}
    after=before|{'2026-07-01':103.}
    row=releases.metric_row(releases.GROUPS['gdp']['metrics'][0],'2026-07-01','quarter',before,after)
    assert row['actual']==8.2 and row['prior_estimate']==4.0
    assert row['previous']==4.1 and row['revised_previous']==4.1
    assert row['previous_period']=='2026-04-01' and row['revision_status']=='unchanged'


def test_vintage_columns_future_values_and_nonfinite_values():
    pairs=[('X','2026-12-03'),('X','2026-12-04')]
    raw='observation_date,X_20261203,X_20261204\n2026-11-01,1,2\n2026-12-04,3,inf\n2026-12-05,4,5'
    data=releases.parse_vintages(raw,pairs)
    assert data[pairs[0]]=={'2026-11-01':1}
    assert data[pairs[1]]=={'2026-11-01':2}
    with pytest.raises(ValueError): releases.parse_vintages('observation_date,X\n2026-11-01,1',pairs)


def test_release_waits_for_source_and_does_not_claim_future_publication(tmp_path,monkeypatch):
    requested=[]
    def handle(request):
        requested.append(str(request.url))
        if '/calendar' in request.url.path:
            return httpx.Response(200,text=calendar())
        return httpx.Response(200,text='<script type="application/ld+json">{"dateModified":"2026-11-06T07:50:00-06:00"}</script>')
    client=httpx.Client
    monkeypatch.setattr(releases.httpx,'Client',lambda **kw:client(transport=httpx.MockTransport(handle)))
    feed=releases.MacroReleases(Store(tmp_path/'test.db'))
    result=feed.fetch('employment',datetime(2026,12,4,15,tzinfo=timezone.utc))
    assert result['status']=='pending' and result['rows']==[] and result['period'] is None
    assert len(requested)==2
    with pytest.raises(ValueError): feed.fetch('employment',datetime(2026,12,4,12,tzinfo=timezone.utc))


def test_failed_refresh_keeps_last_release_and_does_not_downgrade_same_event(tmp_path,monkeypatch):
    store=Store(tmp_path/'test.db');feed=releases.MacroReleases(store)
    now=datetime(2026,12,4,15,tzinfo=timezone.utc)
    monkeypatch.setattr(releases,'now_utc',lambda:now)
    report=dict(id='employment@one',group='employment',published='2026-12-04T08:30:00-05:00',status='ready',rows=[{'actual':-.6}])
    store.set(releases.CACHE,dict(checked=now.isoformat(),items=[report],errors={}))
    def fetch(code,_):
        if code=='employment': return report|{'status':'pending','rows':[]}
        raise httpx.ConnectError('offline')
    monkeypatch.setattr(feed,'fetch',fetch)
    feed.refresh(now)
    view=feed.peek()
    assert view['items'][0]['rows']==report['rows'] and view['items'][0]['cached']
    assert len(view['errors'])==len(releases.GROUPS)


def test_new_releases_are_sorted_and_history_is_retained(tmp_path,monkeypatch):
    store=Store(tmp_path/'test.db');feed=releases.MacroReleases(store)
    now=datetime(2026,12,4,15,tzinfo=timezone.utc)
    monkeypatch.setattr(releases,'now_utc',lambda:now)
    old=dict(id='employment@old',group='employment',published='2026-11-06T08:30:00-05:00',status='ready',rows=[])
    store.set(releases.CACHE,dict(checked=now.isoformat(),items=[old],errors={}))
    def fetch(code,_):
        if code=='employment':return old|{'id':'employment@new','published':'2026-12-04T08:30:00-05:00'}
        raise httpx.ConnectError('offline')
    monkeypatch.setattr(feed,'fetch',fetch);feed.refresh(now)
    assert [r['id'] for r in feed.peek()['items']]==['employment@new','employment@old']
