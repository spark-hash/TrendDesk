from contextlib import asynccontextmanager
import asyncio
import csv
import io
import os
import re
from pathlib import Path
from typing import Annotated, Literal
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field, ConfigDict, model_validator
from .store import Store
from .macro import BUBBLE, Macro
from .sentiment import analysis_context as sentiment_context
from .ai_context import AnalysisBackground
from .market_bottom import bottom_reading
from .market_trend import TrendFeed
from .turning import latest_turns
from .turn_context import TurnContext
from .market_studies import StudyFeed, TIME_LABELS, extended_momentum, rsi_cards, session_indicators
from .study_journal import StudyJournal,HORIZONS,KINDS
from .engine import Engine
from .index_proxy import ALIASES, INDEXES, IndexAnchors, comparison_structure, comparison_vwap, period_points, point_bars, watch_code
from .index_touches import IndexTouches
from .extended_hours import ExtendedFeed, analysis_context, session_clock, session_view
from . import demo
from .advisor import Advisor, AIConfig, ProfileName, snapshot
from . import __version__
from .web_build import WorkbenchBuild
from .entry_score import entry_score
from .point_score import candle_score, history_window, minute_score
from .timeframes import SOURCES, derive
from .release_calendar import ReleaseCalendar
from .macro_releases import MacroReleases
from .backtest import Backtests, STRATEGIES
from .market import bar_end, bounds, calendar, completed, expected_last_close, now_utc, parse_time, ET, MINUTES

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get('TRENDDESK_DATA_DIR') or ROOT/'data')
RsiPeriod = Literal['6','14']
OversoldLevel = Literal['20','30']

def symbol(value):
    value = value.upper().strip().removeprefix('US.')
    if value.split('.')[0] in ('HK','SH','SZ','SG','JP','MY','CA','AU') and '.' in value:
        raise HTTPException(422,'本工具只支持美股和美股 ETF')
    if not re.fullmatch(r'[A-Z][A-Z0-9.\-]{0,11}',value):
        raise HTTPException(422,'请输入美股代码，例如 AAPL 或 US.NVDA')
    return value

class WatchInput(BaseModel):
    symbol: str

class WatchMove(WatchInput):
    anchor: str
    after: bool

class NewsInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True,extra='forbid')
    text: str = Field(min_length=1,max_length=1200)

class NewsResearchInput(NewsInput):
    source: str = Field(default='',max_length=120)
    url: str = Field(default='',max_length=2048,pattern=r'^(https?://[^\s]+)?$')
    published: str = Field(default='',max_length=64)

class HeadlineBatch(BaseModel):
    titles: list[Annotated[str,Field(min_length=1,max_length=1200)]] = Field(min_length=1,max_length=12)

class SettingsInput(BaseModel):
    model_config = ConfigDict(extra='forbid',allow_inf_nan=False)
    port: int = Field(default=11111,ge=1024,le=65535)
    notifications: bool = False
    volume_multiple: float = Field(default=1.5,ge=1,le=5)
    near_percent: float = Field(default=.5,ge=.1,le=3)

class PositionInput(BaseModel):
    model_config = ConfigDict(extra='forbid',allow_inf_nan=False)
    quantity: float = Field(gt=0,le=100000000)
    cost: float = Field(gt=0,le=10000000)
    stop: float | None = Field(default=None,gt=0,le=10000000)
    target: float | None = Field(default=None,gt=0,le=10000000)

    @model_validator(mode='after')
    def ordered(self):
        if self.stop and self.target and self.stop >= self.target:
            raise ValueError('保护价必须低于目标价')
        return self

class BacktestInput(BaseModel):
    model_config = ConfigDict(extra='forbid',allow_inf_nan=False)
    symbols: list[str] = Field(min_length=1,max_length=20)
    start: date
    end: date
    capital: float = Field(default=100000,ge=100,le=100000000)
    fee_bps: float = Field(default=2.5,ge=0,le=100)
    slippage_bps: float = Field(default=5,ge=0,le=100)
    risk_percent: float = Field(default=1,gt=0,le=5)
    target_r: float = Field(default=2,ge=.5,le=10)
    max_bars: int = Field(default=130,ge=1,le=2600)

    @model_validator(mode='after')
    def valid_range(self):
        latest=expected_last_close('1D',now_utc()).astimezone(ET).date()
        if self.start>self.end or (self.end-self.start).days>365 or self.start<date(2010,1,1) or self.end>latest:
            raise ValueError(f'日期须在 2010 年以后、跨度不超过 365 天，结束日最晚 {latest}')
        self.symbols=list(dict.fromkeys(symbol(s) for s in self.symbols))
        return self

def create_app(store=None, run_worker=True):
    workbench = WorkbenchBuild(ROOT,__version__)
    store = store or Store(DATA/'trenddesk.db')
    engine = Engine(store)
    release_calendar = ReleaseCalendar(store)
    macro_releases = MacroReleases(store)
    studies = StudyFeed(engine)
    extended = ExtendedFeed(store)
    index_anchors = IndexAnchors(store)
    index_touches = IndexTouches(store,index_anchors)
    turn_context = TurnContext(engine)
    journal = StudyJournal(engine,studies)
    advisor = Advisor(store)
    macro = Macro(store)
    market_trend=TrendFeed(DATA/'market-trend',engine)
    background=AnalysisBackground(store,macro,studies)
    backtests = Backtests(store,DATA/'backtests')
    @asynccontextmanager
    async def lifespan(app):
        if run_worker:
            engine.start()
            journal.start()
        try:
            yield
        finally:
            journal.close()
            engine.close()
            backtests.close()
    app = FastAPI(title='TrendDesk Local',lifespan=lifespan,docs_url=None,redoc_url=None)
    app.state.engine = engine
    app.state.backtests = backtests
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','localhost']+([] if run_worker else ['testserver']))

    @app.middleware('http')
    async def local_requests(request: Request, call_next):
        origin = request.headers.get('origin')
        if origin and (urlsplit(origin).netloc != request.headers.get('host') or urlsplit(origin).scheme != 'http'):
            return JSONResponse({'detail':'仅允许本地同源请求'},status_code=403)
        if request.method in ('POST','PUT','DELETE','PATCH') and request.headers.get('x-trenddesk') != 'local':
            return JSONResponse({'detail':'缺少本地客户端标识'},status_code=403)
        response=await call_next(request)
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['X-Frame-Options']='DENY'
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-src https://feed.financialjuice.com/widgets/headlines.aspx; frame-ancestors 'none'"
        if request.url.path.startswith('/api'):
            response.headers['Cache-Control']='no-store'
        return response

    @app.get('/')
    def index():
        return HTMLResponse(workbench.page()[1],headers={'Cache-Control':'no-store'})

    @app.get('/api/health')
    def health():
        try:
            build,_=workbench.page()
        except OSError:
            build=None  # A local update may still be replacing an asset.
        return {'app':'trenddesk','version':__version__,'pid':os.getpid(),'ui_build':build}

    @app.post('/api/financialjuice/open-extension-folder')
    def open_extension_folder():
        base=ROOT.parent if ROOT.name=='program' else ROOT
        folder=base/'financialjuice-extension'
        if not (folder/'manifest.json').is_file():
            raise HTTPException(404,'当前安装缺少扩展文件夹，请完整解压 TrendDesk 发布包')
        try:
            os.startfile(str(folder))
        except (AttributeError,OSError):
            return {'path':str(folder),'opened':False}
        return {'path':str(folder),'opened':True}

    @app.get('/api/backtests')
    def backtest_list():
        end=expected_last_close('1D',now_utc()).astimezone(ET).date()
        jobs=[{k:v for k,v in j.items() if k not in ('results','coverage')} for j in store.backtests(20)]
        return {'jobs':jobs,'defaults':{'symbols':[s for s in store.watchlist() if s not in ALIASES][:20],'start':str(end-timedelta(days=180)),
            'end':str(end),'capital':100000,'fee_bps':2.5,'slippage_bps':5,'risk_percent':1,'target_r':2,'max_bars':130}}

    @app.get('/api/ai/config')
    def ai_config():
        return advisor.status()

    def market_bottom(environment):
        return bottom_reading(store.bars('SPY','1D'),environment['indicators'],now_utc())

    @app.get('/api/macro')
    def macro_environment():
        environment=macro.read()
        return dict(environment,bottom=market_bottom(environment))

    @app.get('/api/macro/calendar')
    def macro_calendar(refresh: bool=False):
        return release_calendar.read(refresh)

    @app.get('/api/macro/releases')
    def latest_macro_releases(refresh: bool=False):
        return macro_releases.read(refresh)

    @app.get('/api/macro/sentiment')
    def market_sentiment(refresh: bool=False):
        return macro.sentiment.read(refresh)

    @app.get('/api/macro/sentiment/quotes')
    def market_volatility_quotes():
        return macro.sentiment.intraday()

    @app.post('/api/macro/sentiment/analysis')
    def sentiment_analysis(snapshot_id: str, window: Literal['1y','3y','all']='1y', profile: ProfileName='routine', batch_id: str=''):
        if not advisor.status()['configured']:
            raise HTTPException(409,'请先在「AI 接入」中保存 API Key')
        view=macro.sentiment.displayed_view(snapshot_id)
        if not view:
            raise HTTPException(409,'指标快照已更新，请刷新数据后重新解读')
        if not any(i.get('value') is not None and not (i.get('error') or i.get('stale')) for i in view['items']):
            raise HTTPException(409,'五项指标均缺少新鲜读数，请刷新后再解读')
        context=sentiment_context(view,window)
        if batch_id:
            batch=macro.sentiment.quote_snapshot(batch_id)
            if not batch:
                raise HTTPException(409,'这组盘中报价已过期，请刷新后重新解读')
            context['盘中独立报价（CNBC，美东时间）']=dict(检查时间=batch['checked'],报价=batch['items'])
        return advisor.advise(context,profile,scope='macro')

    @app.get('/api/macro/difficulty')
    def macro_difficulty(refresh: bool=False):
        return market_trend.difficulty(refresh)

    @app.get('/api/market-trend')
    def trend_dashboard(refresh: bool=False):
        return market_trend.read(refresh)

    @app.get('/api/market-trend/history')
    def trend_history(offset: int=0,limit: int=25):
        if offset<0 or not 1<=limit<=100: raise HTTPException(422,'请使用有效的页码')
        return market_trend.history(offset,limit)

    @app.get('/api/market-trend/replay')
    def trend_replay():
        return market_trend.report()

    @app.post('/api/market-trend/analysis')
    def trend_analysis(profile: ProfileName='routine',as_of: str=''):
        if not advisor.status()['configured']: raise HTTPException(409,'请先保存 AI 接入设置')
        view=market_trend.read()
        if not view.get('date') or view['stale']: raise HTTPException(409,'行情未同步至最新收盘，请刷新')
        if view['date']!=as_of: raise HTTPException(409,'市场评分快照已更新，请刷新页面')
        evidence={k:v for k,v in view.items() if k not in ('episodes','changes','busy','error')}
        evidence['changes']=view['changes'][:3]
        return advisor.advise(dict(symbol='SPY',focus='market_trend',as_of=view['date'],evidence=evidence),profile,scope='macro')

    @app.get('/api/turns/{code}')
    def turns(code: str, market: bool=False):
        code=symbol(code)
        if market and code!='SPY': raise HTTPException(422,'大盘见顶模型使用 SPY')
        if code not in engine.symbols(): raise HTTPException(404,'请先将股票加入自选')
        result=latest_turns(code,store.bars(code,'1D'),now_utc(),market)
        if result['readings']:
            result['comparison']=turn_context.read(code,result['date'])
        return result

    @app.post('/api/turns/{code}/analysis')
    def turns_ai(code: str, market: bool=False, profile: ProfileName='routine', as_of: str=''):
        if not advisor.status()['configured']: raise HTTPException(409,'请先在 AI 接入中保存 Key')
        data=turns(code,market)
        if not data['readings']: raise HTTPException(409,data['error'])
        if as_of and as_of!=data['date']: raise HTTPException(409,'日线已更新，请刷新评分')
        return advisor.advise(dict(symbol=data['symbol'],as_of=data['date'],section='日线顶底',
            focus='市场见顶' if market else '个股见顶与见底',evidence=data,**background.stock(data['symbol'])),profile,scope='study')

    @app.post('/api/macro/refresh')
    def macro_refresh():
        environment=macro.read(refresh=True)
        return dict(environment,bottom=market_bottom(environment))

    @app.post('/api/macro/analysis')
    def macro_analysis(profile: ProfileName = 'routine', focus: Literal['all','bubble','bottom']='all'):
        if not advisor.status()['configured']:
            raise HTTPException(409, '请先在「AI 接入」中保存 API Key')
        environment=macro.read()
        context=background.market(environment,bubble_detail=focus=='bubble')
        if focus=='all':
            releases=macro_releases.peek()
            published=[r for r in releases['items'] if r['status'] in ('ready','partial') and not r['cached']]
            if published:
                context['latest_releases']={
                    'method':'按公布事件比较实际值、发布前的前期原值与本次修订后的前期值；缺失项不推断。',
                    'items':published,'checked':releases['checked']}
            difficulty=market_trend.difficulty()
            if not difficulty['stale'] and any(p['score'] is not None for p in difficulty['periods']):
                context['做多环境难度（高分更难，百分位按同进度历史比较）']={
                    '收盘日':difficulty['date'],'周期':difficulty['periods']}
        if focus=='bottom':
            bottom=market_bottom(environment)
            if not bottom['setup']:
                raise HTTPException(409,bottom['note'])
            context.update(focus='bottom',bottom=bottom)
            return advisor.advise(context,profile,scope='macro')
        if focus=='bubble':
            index=next((m for m in context['indicators'] if m.get('code')==BUBBLE),None)
            if not index: raise HTTPException(409,'暂无新鲜的 AI 泡沫指数，请刷新宏观数据')
            context['focus']='bubble'
        if not context['indicators'] and not context['headlines'] and not context['benchmark_returns']:
            raise HTTPException(409, '暂无可用的宏观指标或新闻，请先刷新数据')
        return advisor.advise(context, profile, scope='macro')

    @app.post('/api/news/analysis')
    def news_analysis(value: NewsInput, profile: ProfileName = 'routine'):
        return advisor.advise({'excerpt':value.text}, profile, scope='news')

    @app.post('/api/news/translate')
    def translate_news(value: NewsInput, profile: ProfileName='routine'):
        return advisor.advise({'text':value.text},profile,scope='translation')

    @app.get('/api/news/feed')
    def news_feed(source: Literal['fed','markets'], before_time: str='', before_url: str=''):
        if bool(before_time)!=bool(before_url): raise HTTPException(422,'新闻分页位置不完整')
        return macro.news_page(source,(before_time,before_url) if before_time else None)

    @app.post('/api/news/translate-headlines')
    def translate_headlines(value: HeadlineBatch):
        return advisor.advise(value.model_dump(),scope='headline_translation')

    @app.post('/api/news/research')
    def research_news(value: NewsResearchInput, profile: ProfileName='routine'):
        return advisor.advise(value.model_dump(exclude_defaults=True),profile,scope='news_research')

    @app.get('/api/extended-hours/{code}')
    def extended_chart(code: str, day: date | None=None, rsi_period: RsiPeriod='14', oversold: OversoldLevel='30'):
        code = symbol(code)
        if code not in engine.symbols():
            raise HTTPException(404,'请先选择自选股或基准 ETF')
        if day and day < date(2000,1,2):
            raise HTTPException(422,'超出历史日历范围')
        try:
            view=extended.read(code,day)
            history=view.get('momentum_history',[])
            if view['trade_date']==view['latest_trade_date'] and view['clock']!='休市' and not view['error']:
                rows,error=engine.live_five.read(code,store.settings()['port'])
                if rows:
                    view=session_view(code,date.fromisoformat(view['trade_date']),
                                      view['bars']+[b for b in rows if b['complete']],now_utc())
                view['live_error']=error
                for b in reversed(rows):
                    if b['complete']: continue
                    for session in view['sessions']:
                        if parse_time(session['start'])<=parse_time(b['time'])<parse_time(session['end']):
                            view['forming']=dict(b,session=session['id'])
                            break
                    break
            if day is None and view['clock'] in ('夜盘','盘前'):
                previous=calendar().previous_session(view['trade_date']).date()
                prior=extended.read(code,previous)
                view['previous_chart']=dict(trade_date=prior['trade_date'],
                    sessions=[s for s in prior['sessions'] if s['id']!='overnight' and s['count']],
                    bars=[b for b in extended_momentum(prior['bars'],prior.get('momentum_history',[])) if b['session']!='overnight'])
            view={k:v for k,v in view.items() if k!='momentum_history'}
            view['bars']=extended_momentum(view['bars'],history)
            for s in view['sessions']:
                s['indicators']=session_indicators(view['bars'],s,int(rsi_period),int(oversold))
            if day and str(day)!=view['latest_trade_date']:
                # Freeze historical references before the first overnight bar.
                previous=calendar().previous_session(day).date()
                level_cutoff=bounds(previous.isoformat())[1]+timedelta(seconds=3)
                view['cross_levels']=studies.cross_levels(code,level_cutoff)
                view['levels_as_of']=level_cutoff.astimezone(ET).isoformat()
            return view
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from None

    @app.post('/api/extended-hours/{code}/analysis')
    def extended_analysis(code: str, day: date, session: Literal['all','pre','regular','post','overnight'],
                          as_of: str, profile: ProfileName='routine', rsi_period: RsiPeriod='14', oversold: OversoldLevel='30', indicator: str=''):
        if not advisor.status()['configured']:
            raise HTTPException(409,'请先保存 AI Key')
        view = extended_chart(code,day,rsi_period,oversold)
        context = analysis_context(view,session)
        if view['error'] or not context['as_of']:
            raise HTTPException(409,view['error'] or '所选时段暂无已收盘数据')
        if context['as_of'] != as_of:
            raise HTTPException(409,'所选时段行情已更新，请刷新后再解读')
        if indicator:
            if session=='all': raise HTTPException(422,'请选择一个指标时段')
            s=context['sessions'][0]
            items=s['indicators']
            if indicator!='all' and indicator not in items: raise HTTPException(422,'所选指标暂无数据')
            evidence=items if indicator=='all' else {indicator:items[indicator]}
            return advisor.advise(dict(symbol=view['symbol'],section='交易时段指标',focus=s['label']+' · '+(
                '全部指标' if indicator=='all' else items[indicator]['title']),
                as_of=items.get(indicator,{}).get('at',as_of),trade_date=view['trade_date'],
                period='已收盘 5 分钟线',observed_session=s['label'],observed_is_regular=session=='regular',
                current_clock=view['clock'],clock_observed_at=view['checked_at'],current_is_regular=view['clock']=='常规盘',
                source_status=s['status'],rsi_period=int(rsi_period),oversold_below=int(oversold),evidence=evidence),
                profile,scope='study')
        observed=[b for b in view['bars'] if session=='all' or b['session']==session]
        context['rsi']=rsi_cards(observed,int(rsi_period),int(oversold),5)
        context['rsi']['calculation']='全时段连续五分钟线 Wilder RSI，缺线后重新预热。背离只比较同一时段。'
        field='rsi6' if rsi_period=='6' else 'rsi'
        context['rsi']['latest_confirmed']=next((
            dict(e,confirmed_at=(parse_time(b['time'])+timedelta(minutes=5)).isoformat(),session=b['session'])
            for b in reversed(observed) for e in b.get('divergences',[]) if e['key']==field),None)
        return advisor.advise(dict(symbol=view['symbol'],section='交易时段行情',focus=context['selected'],
                                   as_of=as_of,trading_sessions=context),profile,scope='study')

    @app.get('/api/studies/{code}')
    def stock_studies(code: str, tf: str='1D', section: str='all', rsi_period: RsiPeriod='14', oversold: OversoldLevel='30'):
        code=symbol(code)
        if tf not in TIME_LABELS: raise HTTPException(422,'不支持的研究周期')
        if code not in engine.symbols(): raise HTTPException(404,'请先将股票加入自选')
        if section not in ('all','structure','intraday','fundamental','longterm'): raise HTTPException(422,'未知研究栏目')
        result=studies.read(code,tf,section)
        if section=='intraday':
            result=result | {'current_clock':session_clock(now_utc())}
        if section=='intraday' and result.get('minutes'):
            items=result['sections']['intraday'] | rsi_cards(result['minutes'],int(rsi_period),int(oversold),1)
            result=result | {'sections':result['sections'] | {'intraday':items}}
        return result

    @app.get('/api/study-journal')
    def study_journal(code: str='', tf: str='', horizon: int=5, kind: str=''):
        if tf not in ('','1m',*TIME_LABELS) or horizon not in HORIZONS or (kind and kind not in KINDS):
            raise HTTPException(422,'不支持的复盘筛选条件')
        return journal.report(symbol(code) if code else '',tf,horizon,kind)

    @app.post('/api/studies/{code}/analysis')
    def study_analysis(code: str, section: str, focus: str='all', tf: str='1D', profile: ProfileName='routine', as_of: str='',
                       rsi_period: RsiPeriod='14', oversold: OversoldLevel='30'):
        if not advisor.status()['configured']: raise HTTPException(409,'请先在 AI 接入中保存 Key')
        data=stock_studies(code,tf,section,rsi_period,oversold)
        items=data['sections'].get(section)
        if not items or not data['times'][section]: raise HTTPException(409,'该板块暂无可解读数据')
        if section=='intraday' and focus=='platform_latest' and focus in items:
            focus=items[focus]['id']
        if section=='intraday' and focus.startswith('platform_') and focus not in items:
            for event in data.get('intraday_overlay',{}).get('events',[]):
                if event['id']==focus:
                    items={focus:event}
                    break
        if focus!='all' and focus not in items: raise HTTPException(422,'指标已变化，请刷新')
        stamp=data['times'][section]
        if as_of and stamp!=as_of: raise HTTPException(409,'源数据已更新，请刷新研究面板后解读')
        period={'structure':TIME_LABELS[tf],'intraday':'常规时段 1 分钟','fundamental':'行情估值快照','longterm':'日线'}[section]
        context={'symbol':data['symbol'],'section':section,'focus':focus,'period':period,'as_of':stamp,
            'price_session':'技术指标使用常规盘行情',
            'evidence':items if focus=='all' else {focus:items[focus]},'source_status':data['errors'].get(section)}
        if section=='intraday':
            clock_at=now_utc()
            clock=session_clock(clock_at)
            context.update(observed_session='常规盘',observed_is_regular=True,current_clock=clock,
                           current_is_regular=clock=='常规盘',clock_observed_at=clock_at.astimezone(ET).isoformat())
            context.update(expected_minute=data['expected_minute'],missing_minutes=data['minute_gaps'])
            if focus in ('all','rsi','rsi_div'):
                context.update(rsi_period=int(rsi_period),oversold_below=int(oversold))
            if focus in items and items[focus].get('at'):
                context['as_of']=items[focus]['at']
                cutoff=parse_time(context['as_of'])
                opening=bounds(cutoff.astimezone(ET).date().isoformat())[0]
                elapsed=int((cutoff-opening).total_seconds()//60)
                known={b['time'] for b in data['minutes'] if opening<=parse_time(b['time'])<cutoff}
                context.update(expected_minute=context['as_of'],missing_minutes=max(0,elapsed-len(known)))
        if section=='longterm':
            context.update(expected_daily=data['expected_daily'])
        if section=='intraday' and focus in items and items[focus].get('at'):
            context.update(background.stock(data['symbol'],cutoff=parse_time(context['as_of'])))
        else:
            context.update(background.stock(data['symbol'],study=data))
        return advisor.advise(context,profile,scope='study')

    @app.post('/api/ai/models')
    def ai_models():
        return advisor.models()

    @app.get('/api/ai/usage')
    def ai_usage():
        return advisor.usage

    @app.put('/api/ai/config')
    def ai_configure(value: AIConfig):
        return advisor.configure(value)

    @app.post('/api/ai/advice/{code}')
    def ai_advice(code: str, profile: ProfileName = 'routine', extended_hours: bool=False):
        if not advisor.status()['configured']:
            raise HTTPException(409,'请先配置 OpenAI API Key')
        code = symbol(code)
        market = snapshot(engine, code)
        market['clock_et'] = session_clock(now_utc())
        market['price_session'] = '评分和信号使用常规盘'
        if extended_hours:
            market['trading_sessions'] = analysis_context(extended.read(code))
        research=None
        if profile == 'deep':
            research=studies.read(code,'1D')
            market['studies']={k:research[k] for k in ('times','sections','errors','minute_gaps','expected_minute','expected_daily')}
            market['studies']['sections']={k:v for k,v in research['sections'].items() if k!='fundamental'}
        market.update(background.stock(code,study=research))
        return advisor.advise(market, profile)

    @app.post('/api/ai/session-volume/{code}')
    def volume_analysis(code: str, day: date, band: Literal['缩量','平量','放量'], final: bool,
                        threshold: float, profile: ProfileName='routine'):
        code=symbol(code)
        if code not in engine.symbols(): raise HTTPException(404,'请先选择自选股或基准 ETF')
        v=engine.session_volume(code,now_utc())
        if not v['band']: raise HTTPException(409,v['status'])
        if (v['date'],v['band'],bool(v.get('final')),v['threshold'])!=(str(day),band,final,threshold):
            raise HTTPException(409,'成交量档位或口径已更新，请查看最新行情后再解读')
        if not advisor.status()['configured']: raise HTTPException(409,'请先在「AI 接入」中保存 API Key')
        context=dict(symbol=code,section='常规盘全天成交量',as_of=v['as_of'],evidence=v,
                     focus='用白话解释成交量与前20个交易日日均量的差距、所属档位和参与度。区分盘中估算与收盘确认。说明半日折算的局限（若适用）。不要把量能等同于涨跌方向，不要推断资金流入流出。',
                     **background.stock(code))
        answer=advisor.advise(context,profile,scope='study')
        return dict(answer, volume_snapshot=dict(symbol=code,at=v['as_of'],ratio=v['ratio'],status=v['status']))

    @app.post('/api/ai/condition/{code}')
    def condition_analysis(code: str, label: str, group: str, as_of: str, profile: ProfileName='routine'):
        if not advisor.status()['configured']: raise HTTPException(409,'请先保存 AI Key')
        market=snapshot(engine,symbol(code))
        if market['bar_close_time']!=as_of: raise HTTPException(409,'条件数据已更新，请重试')
        item=next((c for c in market['conditions'] if c['label']==label and c['group']==group),None)
        if not item: raise HTTPException(422,'没有找到该项条件')
        return advisor.advise({'symbol':market['symbol'],'period':'15 分钟信号及其上级周期条件','as_of':as_of,
            'section':group,'focus':label,'session':market['session'],'evidence':item,**background.stock(market['symbol'])},profile,scope='study')

    @app.post('/api/ai/entry-score/{code}')
    def score_analysis(code: str, snapshot_id: str, profile: ProfileName='routine'):
        code = symbol(code)
        if not advisor.status()['configured']:
            raise HTTPException(409,'请先在 AI 接入中保存 Key')
        market = engine.state(code)
        item = next((i for i in market['items'] if i['symbol'] == code), None)
        if item is None:
            raise HTTPException(404,'请先选择自选股或基准 ETF')
        score = entry_score(item, market)
        if score['paused']:
            raise HTTPException(409,score['verdict'])
        if score['snapshot_id'] != snapshot_id or score['total'] is None:
            raise HTTPException(409,'评分已更新或数据不足，请刷新后重试')
        return advisor.advise(dict(symbol=code, as_of=score['as_of'], section='多周期做多评分', score_basis='日线、小时及15分钟；顺势突破和回调转强取高分。前20根15分钟均量，同一时刻量比未启用。',
            focus='解释两套规则的得失分、缺少的确认与失效条件。保留规则原分；分数不代表胜率。',
            evidence=score,**background.stock(code)),profile,scope='study')

    @app.get('/api/point-score/{code}')
    def point_score(code: str, tf: str, at: datetime, mode: Literal['live','demo']='live'):
        code=symbol(code)
        if at.tzinfo is None or tf not in ('1m',*TIME_LABELS):
            raise HTTPException(422,'请选择图表上的有效时间和周期')
        now=now_utc()
        if mode=='demo':
            frames=demo.dataset().get(code)
            if not frames or tf=='1m': raise HTTPException(404,'此标的没有对应的演示行情')
            chart=frames[tf]
        elif code not in engine.symbols():
            raise HTTPException(404,'请先选择自选标的')
        elif tf=='1m':
            points=studies.read(code,'1D','intraday')['minutes']
            index=next((i for i,b in enumerate(points) if parse_time(b['time'])==at),None)
            if index is None: raise HTTPException(409,'该分钟没有已收盘数据，请刷新分时图')
            return minute_score(points,index) | {'symbol':code,'tf':tf,'at':at.isoformat(),'cutoff':bar_end(points[index],tf).isoformat()}
        else:
            frames=engine.get_bars(code)
            base=SOURCES.get(tf,tf)
            bars=frames[base] if base in frames else store.bars(code,base)
            chart=derive(tf,completed(bars,base,now)) if tf in SOURCES else bars
        bar=next((b for b in chart if parse_time(b['time'])==at),None)
        cutoff=bar_end(bar,tf) if bar else None
        if not cutoff or cutoff+timedelta(seconds=3)>now:
            raise HTTPException(409,'请选择已经收盘的 K 线，未来留白和未收盘周期无法评分')
        settings=store.settings()
        score=candle_score(frames,cutoff,settings)
        if mode=='live' and score['total'] is None:
            try:
                frames=history_window(code,settings['port'],cutoff.astimezone(ET).date(),now.astimezone(ET).date())
                score=candle_score(frames,cutoff,settings)
            except (RuntimeError,ValueError,OSError) as exc:
                raise HTTPException(409,'历史覆盖不足，OpenD 补取失败：'+str(exc)[:160]) from None
        return score | {'symbol':code,'tf':tf,'at':at.isoformat(),'cutoff':cutoff.isoformat()}

    @app.post('/api/ai/point-score/{code}')
    def point_score_ai(code: str, tf: str, at: datetime, profile: ProfileName='routine', snapshot_id: str='',
                       latest_minute: bool=False):
        if not advisor.status()['configured']: raise HTTPException(409,'请先在 AI 接入中保存 Key')
        score=point_score(code,tf,at,'live')
        if latest_minute and (tf!='1m' or not engine.connected or
                              parse_time(score['cutoff'])!=expected_last_close('1m',now_utc())):
            raise HTTPException(409,'最新分钟评分已过期或行情断开，请等待最新收盘数据')
        if score['total'] is None or (snapshot_id and snapshot_id!=score.get('snapshot_id')):
            raise HTTPException(409,'评分不可用或快照已更新，请重新选点')
        return advisor.advise(dict(symbol=score['symbol'],as_of=score['cutoff'],section='日内分钟做多评分' if tf=='1m' else '多周期做多评分',
            score_basis=('1分钟收盘的VWAP、MACD、RSI、量能及阳线五项，暂无对应成交回测。' if tf=='1m' else
                         '日线、小时及15分钟；突破和回调取高分；前20根15分钟均量，同一时刻量比未启用。'),
            evaluation='最新已收盘分钟' if latest_minute else '所选已收盘时点，按当前规则重算',
            focus='只解释所选时点可知的证据，不推测后续行情或胜率。',evidence=score,
            **background.stock(score['symbol'],cutoff=parse_time(score['cutoff']))),profile,scope='study')

    @app.post('/api/backtests',status_code=202)
    def backtest_start(value: BacktestInput):
        params=value.model_dump(mode='json')|{'settings':store.settings(),'port':store.settings()['port']}
        try: return backtests.start(params)
        except ValueError as exc: raise HTTPException(409,str(exc))

    @app.get('/api/backtests/{job_id}')
    def backtest_get(job_id: str):
        job=store.backtest(job_id)
        if not job: raise HTTPException(404,'未找到回测')
        return job

    @app.post('/api/backtests/{job_id}/cancel')
    def backtest_cancel(job_id: str):
        job=backtest_get(job_id)
        if job['status'] in ('queued','running') and backtests.active==job_id: backtests.cancelled.set()
        return {'ok':True}

    @app.get('/api/backtests/{job_id}/export')
    def backtest_export(job_id: str):
        job=backtest_get(job_id)
        buffer=io.StringIO()
        writer=csv.writer(buffer)
        writer.writerow(['策略','股票','信号时间','入场时间','退出K线结束时间','入场价','退出价','数量','净盈亏USD','交易收益%','手续费USD','退出原因','前两根止损','持仓曾达+0.5R'])
        for kind,result in job['results'].items():
            for t in result['trades']:
                writer.writerow([STRATEGIES[kind],t['symbol'],t['signal_time'],t['entry_time'],t['exit_time'],t['entry_price'],t['exit_price'],t['quantity'],t['pnl'],t['return_pct'],t['entry_fee']+t['exit_fee'],t['reason'],t.get('early_stop',''),t.get('half_r_path','')])
        return Response('\ufeff'+buffer.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="trenddesk-backtest.csv"'})

    def daily_average_rows(rows):
        values={b['time'][:10]:[b['time'][:10],b['high'],b['low'],b['close'],b.get('open')] for b in rows}
        # A missing session must not shorten the lookback or a forward-return horizon.
        tail=[]
        if values:
            for session in reversed(calendar().sessions_in_range(min(values),max(values))):
                row=values.get(session.date().isoformat())
                if not row or not (0<row[2]<=row[3]<=row[1]): break
                tail.append(row)
        return tail[::-1]

    @app.get('/api/daily-averages/{code}')
    def daily_averages(code: str):
        code=symbol(code)
        if code not in engine.symbols(): raise HTTPException(404,'请先选择自选股或基准 ETF')
        now=now_utc()
        expected=expected_last_close('1D',now).astimezone(ET).date().isoformat()
        rows=completed(store.bars(code,'1D'),'1D',now)
        return dict(symbol=code,expected=expected,rows=daily_average_rows(rows))

    @app.get('/api/intraday-quote/{code}')
    async def intraday_quote(code: str, after: str=''):
        code=symbol(code)
        if code not in engine.symbols(): raise HTTPException(404,'请先选择自选股或基准 ETF')
        # Each reader compares against its own cursor. Reading never consumes another tab's quote.
        for _ in range(5):
            if after: await asyncio.sleep(1)
            now=now_utc().astimezone(ET)
            session=bounds(now.date().isoformat())
            active=bool(session and session[0]<=now<session[1])
            connected=engine.connected
            quote=engine.quotes.get(code)
            usable=(active and connected and engine.quote_fresh(quote,now) and
                    session[0]<=parse_time(quote['time'])<session[1])
            stamp=parse_time(quote['time']).astimezone(ET).isoformat() if usable else None
            price=quote['price'] if usable else None
            cursor=f'{active}/{connected}/{stamp}/{price}'
            if cursor!=after: break
        return dict(symbol=code,et=now.isoformat(),open=active,connected=connected,
                    quote_time=stamp,price=price,cursor=cursor)

    @app.get('/api/state')
    def state(selected: str='NVDA',timeframe: str='1D',mode: str='live',study_timeframe: str=''):
        index = watch_code(selected) if mode == 'live' else None
        selected = ALIASES[index] if index else symbol(selected)
        if timeframe not in TIME_LABELS or mode not in ('live','demo') or (study_timeframe and study_timeframe not in TIME_LABELS):
            raise HTTPException(422,'不支持的周期或模式')
        result = demo.state(selected,timeframe,store.settings()) if mode=='demo' else engine.state(selected,timeframe)
        if mode=='live' and study_timeframe and selected in engine.symbols():
            rows,err=(result['chart'],result['chart_error']) if study_timeframe==timeframe else engine.chart_rows(selected,study_timeframe,now_utc())
            result['study_tail']={'tf':study_timeframe,'bars':rows[-2:],'error':err}
        if mode=='live' and result['chart']:
            result['cross_levels']=studies.cross_levels(selected,now_utc())
        if index:
            result['index_chart'] = index_anchors.chart(selected, timeframe, result['chart'], now_utc())
        proxy_etfs = {ALIASES[s] for s in result['watchlist'] if s in ALIASES}
        if index:
            proxy_etfs.add(selected)
        for item in result['items']:
            item['entry_score'] = entry_score(item, result)
            if mode == 'live' and item['symbol'] in proxy_etfs:
                item['index_bar'] = index_anchors.last_bar(item['symbol'], now_utc())
        return result

    @app.get('/api/index-comparison/{etf}')
    def index_comparison(etf: str, tf: str, day: date | None=None, prior: date | None=None,
                         at: datetime | None=None, span: Literal['1','5']='1'):
        if etf not in INDEXES or tf not in {*TIME_LABELS,'minute'}:
            raise HTTPException(422,'不支持的参考指数或周期')
        if prior and (not day or prior >= day):
            raise HTTPException(422,'前一交易日必须早于所选日期')
        now = now_utc()
        if at and (at.tzinfo is None or not 2001<=at.year<=2038):
            raise HTTPException(422,'需要有效的含时区行情时间')
        cutoff = now
        if at:
            period = span+'m' if tf=='minute' else tf
            end = bar_end({'time':at.isoformat()},period)
            if end is None:
                end = at+timedelta(minutes=MINUTES.get(period,0))
            cutoff = min(now,end+timedelta(seconds=3))
        factors = index_anchors.reference(etf)['factors']
        result = dict(code=INDEXES[etf][1], bars=[], five=[], sessions=[], extended=[], warnings=[])
        if not factors:
            result['warnings'].append('缺少同期指数换算基准')
            return result
        if tf == 'minute':
            result['quote_factors'] = factors[-2:]
            native = studies.external(etf,now,'intraday')
            result['bars'] = point_bars(native['minute'],factors)
            result['five'] = point_bars(completed(store.bars(etf,'5m'),'5m',now),factors)
            if native['errors']:
                result['warnings'].append('一分钟行情暂缺')
        elif tf in ('1W','1M'):
            result['bars'] = period_points(point_bars(store.bars(etf,'1D'),factors),tf,now)[-240:]
        else:
            rows, _ = engine.chart_rows(etf,tf,now)
            result['bars'] = point_bars(rows,factors)
        for trade_day in [d for d in (prior,day) if d]:
            if not 2001 <= trade_day.year <= 2038:
                raise HTTPException(422,'日期超出行情范围')
            try:
                view = extended.read(etf,trade_day)
            except ValueError as exc:
                raise HTTPException(422,str(exc)) from None
            result['extended'].extend(point_bars(view['bars'],factors))
            result['sessions'].extend(view['sessions'])
            if view['error']:
                result['warnings'].append('部分扩展时段行情暂缺')
        if tf == 'minute':
            comparison_vwap(result)
        elif tf not in ('1W','1M'):
            daily = completed(store.bars(etf,'1D'),'1D',cutoff)
            result['daily'] = daily_average_rows(point_bars(daily,factors))
        result['structure'] = comparison_structure(result,tf,cutoff)
        result['structure']['zones'] = index_anchors.cross_levels(etf,cutoff)['zones']
        return result

    @app.get('/api/index-touches/{code}/{etf}')
    def benchmark_touches(code: str, etf: str):
        if etf not in INDEXES:
            raise HTTPException(404, '该 ETF 没有对应指数')
        return index_touches.read(symbol(code),etf)

    @app.get('/api/index-cross-levels/{etf}')
    def index_cross_levels(etf: str, at: datetime, tf: str='1m'):
        if etf not in INDEXES:
            raise HTTPException(404, '该 ETF 没有对应指数')
        if at.tzinfo is None or not 2001 <= at.year <= 2038 or tf not in {*TIME_LABELS,'1m'}:
            raise HTTPException(422, '需要有效的含时区行情时间和图表周期')
        end = bar_end({'time':at.isoformat()},tf) or at
        cutoff = min(now_utc(),end+timedelta(seconds=3))
        return index_anchors.cross_levels(etf,cutoff)

    @app.get('/api/index-reference/{etf}')
    def index_reference(etf: str):
        if etf not in INDEXES:
            raise HTTPException(404, '该 ETF 没有对应指数')
        return index_anchors.reference(etf)

    @app.get('/api/index-anchor/{etf}')
    def index_anchor(etf: str):
        if etf not in INDEXES:
            raise HTTPException(404, '该 ETF 没有配置指数换算')
        return index_anchors.get(etf)

    @app.post('/api/watchlist')
    def add_watch(value: WatchInput):
        s = watch_code(value.symbol) or symbol(value.symbol)
        if len(store.watchlist())>=50 and s not in store.watchlist():
            raise HTTPException(400,'第一版最多监控 50 只自选股')
        store.add(s)
        return {'symbol':s, 'proxy_etf': ALIASES[s]} if s in ALIASES else {'symbol':s}

    @app.put('/api/watchlist/order')
    def move_watch(value: WatchMove):
        try:
            return store.move_watch(watch_code(value.symbol) or symbol(value.symbol),
                                    watch_code(value.anchor) or symbol(value.anchor),value.after)
        except ValueError as exc:
            raise HTTPException(409,str(exc))

    @app.delete('/api/watchlist/{code}')
    def remove_watch(code: str):
        s=watch_code(code) or symbol(code)
        if s in store.positions():
            raise HTTPException(400,'该股票仍有持仓计划，请先移除持仓记录再移出自选')
        store.remove(s)
        return {'ok':True}

    @app.put('/api/settings')
    def settings(value: SettingsInput):
        old=store.settings()
        store.set('settings',value.model_dump())
        if old['port']!=value.port: engine.reconnect.set()
        return value

    @app.post('/api/reconnect')
    def reconnect():
        engine.reconnect.set()
        return {'ok':True}

    @app.put('/api/positions/{code}')
    def position(code: str,value: PositionInput):
        s=symbol(code)
        if s not in store.watchlist() and s not in ('SPY','QQQ'):
            raise HTTPException(400,'请先把该股票加入自选')
        store.position(s,value.model_dump())
        return {'ok':True}

    @app.delete('/api/positions/{code}')
    def remove_position(code: str):
        store.position(symbol(code),None)
        return {'ok':True}

    @app.post('/api/events/ack')
    def acknowledge():
        store.acknowledge()
        return {'ok':True}

    @app.get('/api/events/export')
    def export():
        buffer=io.StringIO()
        writer=csv.writer(buffer)
        writer.writerow(['时间 UTC','股票','类型','原因','触发价','K线时间'])
        for e in store.events(10000):
            values=[e['created'],e['symbol'],e['title'],e['detail'],e['price'],e['bar_time']]
            writer.writerow(["'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v for v in values])
        return Response('\ufeff'+buffer.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="trenddesk-signals.csv"'})

    app.mount('/static',StaticFiles(directory=ROOT/'web'),name='static')
    return app

app = create_app()
