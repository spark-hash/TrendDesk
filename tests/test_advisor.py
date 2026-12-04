from types import SimpleNamespace
import threading
import httpx
import pytest
from fastapi import HTTPException
from app import advisor


def test_local_model_catalog_and_effort_survive_restart(tmp_path,monkeypatch):
    from app.store import Store
    store=Store(tmp_path/'models.db')
    monkeypatch.setenv('OPENAI_API_KEY','fixture-account')
    calls=[]
    def list_models(url,**kwargs):
        calls.append(url)
        return httpx.Response(200,request=httpx.Request('GET',url),json={'data':[{'id':'gpt-6.2-sol-2026-11-01'}]})
    monkeypatch.setattr(httpx,'get',list_models)
    api=advisor.Advisor(store)
    catalog=api.models()
    config=advisor.AIConfig(model='gpt-5.4-mini',effort='low',deep={'model':catalog['models'][0],'effort':'max'})
    assert api.configure(config)['catalog']==catalog
    restarted=advisor.Advisor(store)
    assert restarted.status()['catalog']==catalog
    assert restarted.status()['profiles']['deep']==config.deep.model_dump()
    assert len(calls)==1
    monkeypatch.setattr(httpx,'get',lambda *a,**kw: httpx.Response(403,request=httpx.Request('GET',a[0])))
    with pytest.raises(HTTPException):
        restarted.models()
    assert restarted.status()['catalog']==catalog
    with pytest.raises(ValueError):
        advisor.ModelChoice(model=config.deep.model,effort='none')
    with pytest.raises(ValueError):
        advisor.ModelChoice(model='unknown',effort='unlimited')
    monkeypatch.setenv('OPENAI_API_KEY','different-fixture-account')
    assert advisor.Advisor(store).status()['catalog'] is None
    assert restarted.configure(advisor.AIConfig(model='gpt-5.4-mini',key=''))['catalog'] is None
    assert store.get('ai_model_catalog_v1') is None


def test_market_analysis_returns_same_snapshot_date(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.market_trend import TrendFeed
    from app.store import Store
    monkeypatch.setenv('OPENAI_API_KEY','test')
    day='2026-11-25'
    view=dict(date=day,stale=False,changes=[],validation={'bottom':dict(hits=30,n=46,events=75)})
    monkeypatch.setattr(TrendFeed,'read',lambda self:view)
    calls=[]
    def respond(self,payload,scope):
        calls.append(payload['model'])
        answer='覆盖率75%' if len(calls)==1 else '市场仍然承压。'
        return {'model':payload['model']},answer,{},'test-id'
    monkeypatch.setattr(advisor.Advisor,'_respond',respond)
    with TestClient(create_app(Store(tmp_path/'test.db'),False),headers={'X-TrendDesk':'local'}) as client:
        for profile in ('routine','deep'):
            reply=client.post('/api/market-trend/analysis',params=dict(profile=profile,as_of=day))
            assert reply.status_code==200 and reply.json()['as_of']==day
            assert '30/75（40.0%）' in reply.json()['text'] and '覆盖率75%' not in reply.json()['text']
            assert ('仅显示模型快照' in reply.json()['text'])==(profile=='routine')
        assert client.post('/api/market-trend/analysis',params=dict(as_of='2025-01-02')).status_code==409
    assert len(set(calls))==2


def test_entry_score_ai_uses_displayed_snapshot(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.store import Store
    from app.entry_score import entry_score
    app = create_app(store=Store(tmp_path/'entry.db'), run_worker=False)
    condition = dict(group='共同条件', label='示例趋势条件', met=True, max_points=100, evidence='测试行情')
    item = dict(symbol='AMD', analysis=dict(ready=True, fresh=True, conditions=[condition],
                bar_close_time='2026-11-25T16:00:00-05:00'), position={'cost':123})
    market = dict(mode='live', market={'open':False}, items=[item])
    monkeypatch.setattr(app.state.engine, 'state', lambda code: market)
    monkeypatch.setattr(advisor.Advisor, 'status', lambda self: {'configured':True})
    monkeypatch.setattr('app.ai_context.AnalysisBackground.stock',lambda self,code:{'macro':{},'fundamentals':{}})
    calls = []
    def capture(self, data, profile, *, scope):
        calls.append(data)
        assert profile == 'deep' and scope == 'study'
        return {'text':'测试解读'}
    monkeypatch.setattr(advisor.Advisor, 'advise', capture)
    with TestClient(app, headers={'X-TrendDesk':'local'}) as client:
        url = '/api/ai/entry-score/AMD'
        assert client.post(url, params={'snapshot_id':'expired'}).status_code == 409
        score = entry_score(item, market)
        r = client.post(url, params={'snapshot_id':score['snapshot_id'], 'profile':'deep'})
        assert r.status_code == 200 and len(calls) == 1
        assert calls[0]['evidence'] == score and 'position' not in str(calls)


def test_response_cache_errors_and_secrets(monkeypatch):
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    api = advisor.Advisor()
    market = dict(symbol='AMD', session='收盘复盘', bar_close_time='2026-11-25T16:00:00-05:00', quote=None)
    with pytest.raises(HTTPException, match='配置|填写'):
        api.advise(market)
    status = api.configure(advisor.AIConfig(model='test-model',key='test-only'))
    assert status['configured'] and status['model']=='test-model' and 'test-only' not in str(status)
    calls = []
    def respond(url, json, headers, timeout):
        calls.append(json)
        assert headers['Authorization']=='Bearer test-only' and 'test-only' not in str(json)
        return httpx.Response(200,request=httpx.Request('POST',url),headers={'x-request-id':f'req-{len(calls)}','x-ratelimit-remaining-tokens':'990'},
                              json={'model':json['model']+'-snapshot','reasoning':json.get('reasoning'),
                                    'usage':{'total_tokens':10,'input_tokens':6,'output_tokens':4,
                                             'output_tokens_details':{'reasoning_tokens':2}},
                                    'status':'completed','output':[
            {'type':'message','content':[{'type':'output_text','text':'观察量能'}]}]})
    monkeypatch.setattr(httpx,'post',respond)
    quick=api.advise(market)
    assert quick['text']=='观察量能' and not quick['cached']
    assert quick['receipt']==dict(requested_model='test-model',requested_effort=None,
                                  returned_model='test-model-snapshot',returned_effort=None,request_id='req-1')
    assert api.advise(market)['model']=='test-model' and len(calls)==1
    assert 'reasoning' not in calls[0]
    deep=api.advise(market,'deep')
    assert deep['profile']=='deep' and deep['receipt']['returned_effort']=='high'
    assert deep['receipt']['request_id']=='req-2'
    assert calls[1]['model']=='gpt-5.4' and calls[1]['reasoning']=={'effort':'high'}
    assert api.advise(market)['profile']=='routine' and len(calls)==2
    assert api.advise(market)['cached'] and api.advise(market)['receipt']==quick['receipt']
    assert api.usage['total_tokens']==20 and api.usage['reasoning_tokens']==4
    assert api.usage['latest']['remaining_tokens']=='990'
    monkeypatch.setattr(httpx,'get',lambda url,**kw:httpx.Response(200,request=httpx.Request('GET',url),
                        json={'data':[{'id':'z-custom'},{'id':'a-audio'},{'id':'a-audio'}]}))
    assert api.models()['models']==['a-audio','z-custom']
    with pytest.raises(ValueError):
        advisor.AIConfig(model='gpt-4.1-mini',effort='high')
    api.configure(advisor.AIConfig(model='other'))
    monkeypatch.setattr(httpx,'post',lambda url,**kw:httpx.Response(401,request=httpx.Request('POST',url)))
    with pytest.raises(HTTPException,match='密钥未通过验证'):
        api.advise(market)


def test_snapshot_blocks_stale_quotes_and_omits_private_fields(monkeypatch):
    from datetime import datetime, timezone
    now=datetime(2026,11,25,16,tzinfo=timezone.utc)
    quote=dict(price=100,time=now.isoformat(),name='ignored')
    engine=SimpleNamespace(lock=threading.Lock(),symbols=lambda:['AMD'],get_bars=lambda s:{},
                           store=SimpleNamespace(settings=lambda:{},bars=lambda *args:[]),connected=True,errors={},
                           loaded={'AMD':'2026-11-25'},quotes={'AMD':quote},quote_fresh=lambda *args:False)
    a=dict(ready=True,fresh=True,relative_strength=None,bar_close_time=now.isoformat(),close=100,conditions=[],signals=[],
           support=95,resistance=105,stop=95,target_2r=110,position={'cost':99})
    monkeypatch.setattr(advisor,'now_utc',lambda:now)
    monkeypatch.setattr(advisor,'analyze',lambda *args,**kw:a)
    with pytest.raises(HTTPException,match='实时报价'):
        advisor.snapshot(engine,'AMD')
    engine.quote_fresh=lambda *args:True
    result=advisor.snapshot(engine,'AMD')
    assert result['quote']==dict(price=100,time=now.isoformat()) and 'position' not in result
    monkeypatch.setattr(advisor,'market_status',lambda t:dict(open=False,close_confirmation=False))
    result=advisor.snapshot(engine,'AMD')
    assert result['session']=='收盘复盘' and result['quote'] is None

@pytest.mark.parametrize('tf,title', [('1m','日内分钟做多评分'),('1D','多周期做多评分')])
def test_point_ai_identifies_score_and_selected_close(tmp_path,monkeypatch,tf,title):
    import json
    from datetime import datetime
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.store import Store
    from app.market_studies import StudyFeed
    monkeypatch.setenv('OPENAI_API_KEY','test')
    app=create_app(Store(tmp_path/'scope.db'),False)
    engine=app.state.engine
    at='2025-06-03T09:30:00-04:00'
    day='2025-06-03T00:00:00-04:00'
    minute=dict(time=at,open=99,high=101,low=99,close=100,vwap=99,dif=2,dea=1,rsi=60,volume_ratio20=2,volume=1000)
    monkeypatch.setattr(engine,'symbols',lambda:['SPY'])
    monkeypatch.setattr(StudyFeed,'read',lambda *args:{'minutes':[minute]})
    monkeypatch.setattr(engine,'get_bars',lambda code:{'1D':[dict(minute,time=day)]})
    monkeypatch.setattr('app.main.candle_score',lambda *args:dict(total=70,setups=[],snapshot_id='sample',verdict='当时部分条件满足'))
    monkeypatch.setattr('app.ai_context.AnalysisBackground.stock',lambda *args,**kwargs:{})
    calls=[]
    def respond(self,payload,scope):
        calls.append(json.loads(payload['input']))
        assert '不可跨用' in payload['instructions']
        return {},'观察量能。',{},'test'
    monkeypatch.setattr(advisor.Advisor,'_respond',respond)
    with TestClient(app,headers={'X-TrendDesk':'local'}) as client:
        query=dict(tf=tf,at=at if tf=='1m' else day)
        point=client.get('/api/point-score/SPY',params=query).json()
        result=client.post('/api/ai/point-score/SPY',params=dict(query,snapshot_id=point['snapshot_id']))
        assert result.status_code==200,result.text
        assert result.json()['text'].startswith(title+' · 所选已收盘时点')
        assert point['cutoff'] in result.json()['text'] and calls[0]['section']==title
        assert ('VWAP' in calls[0]['score_basis'])==(tf=='1m')
        if tf=='1m':
            query.update(latest_minute=True,snapshot_id=point['snapshot_id'])
            clock=datetime.fromisoformat('2025-06-03T09:31:05-04:00')
            monkeypatch.setattr('app.main.now_utc',lambda:clock)
            assert client.post('/api/ai/point-score/SPY',params=query).status_code==409
            engine.connected=True
            clock=clock.replace(minute=32)
            assert client.post('/api/ai/point-score/SPY',params=query).status_code==409
            assert len(calls)==1
            clock=clock.replace(minute=31)
            recovered=client.post('/api/ai/point-score/SPY',params=query)
            assert recovered.status_code==200
            assert '最新已收盘分钟' in recovered.json()['text']
