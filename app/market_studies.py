from datetime import timedelta
from math import isfinite
from statistics import mean
from threading import Lock
from time import monotonic
from .analysis import atr, sma
from .market import ET, TIME_LABELS, bar_end, bounds, calendar, completed, expected_last_close, now_utc, parse_time
from .timeframes import weekly, closed_frames
from .provider import MoomooProvider
from .filings import financials
from .technicals import card, geometry, pivots
from .intraday_structure import replay
from .point_score import minute_score
from .cross_levels import ranked_zones

def ema(values,period):
    out=[]
    seed=[]
    current=None
    for v in values:
        if v is not None:
            if current is None:
                seed.append(v)
                if len(seed)==period: current=mean(seed)
            else: current+=(v-current)*2/(period+1)
        out.append(current)
    return out


def wilder_rsi(values,period=14):
    out=[None]*len(values)
    if len(values)<=period: return out
    changes=[b-a for a,b in zip(values,values[1:])]
    gain=mean(max(v,0) for v in changes[:period])
    loss=mean(max(-v,0) for v in changes[:period])
    for i in range(period,len(values)):
        if i>period:
            gain=((period-1)*gain+max(0,changes[i-1]))/period
            loss=((period-1)*loss+max(0,-changes[i-1]))/period
        out[i]=100*gain/(gain+loss) if gain+loss else 50
    return out


def momentum_values(prices):
    fast,slow=ema(prices,12),ema(prices,26)
    dif=[a-b if a is not None and b is not None else None for a,b in zip(fast,slow)]
    return dif,ema(dif,9),wilder_rsi(prices),wilder_rsi(prices,6)


def opposed(first,last,field,key,sign):
    return (first.get(key) is not None and last.get(key) is not None
            and sign*(last[field]-first[field])>0 and sign*(last[key]-first[key])<0)


def mark_divergences(rows,minutes):
    # Each event belongs to the closing bar that made both right-hand bars known.
    starts=[0]+[i for i in range(1,len(rows)) if rows[i].get('session')!=rows[i-1].get('session')
                or parse_time(rows[i]['time'])-parse_time(rows[i-1]['time'])!=timedelta(minutes=minutes)]
    for start,end in zip(starts,starts[1:]+[len(rows)]):
        segment=rows[start:end]
        for field,sign,label in [('high',1,'顶背离'),('low',-1,'底背离')]:
            indices=pivots(segment,field)
            for a,b in zip(indices,indices[1:]):
                if b-a<3: continue
                first,last,confirmed=segment[a],segment[b],segment[b+2]
                for key in ('dif','rsi','rsi6'):
                    if opposed(first,last,field,key,sign):
                        confirmed.setdefault('divergences',[]).append(dict(
                            key=key,label=label,first=first['time'],second=last['time'],
                            prices=[first[field],last[field]],values=[first[key],last[key]]))


def extended_momentum(bars,history=()):
    prefix=[dict(b) for b in history if b.get('complete') is not False]
    rows=prefix+[dict(b) for b in bars if b.get('complete') is not False]
    starts=[0]+[i for i in range(1,len(rows)) if
                parse_time(rows[i]['time'])-parse_time(rows[i-1]['time'])!=timedelta(minutes=5)]
    for start,end in zip(starts,starts[1:]+[len(rows)]):
        segment=rows[start:end]
        dif,dea,rsi,rsi6=momentum_values([b['close'] for b in segment])
        for b,d,s,r,fast in zip(segment,dif,dea,rsi,rsi6):
            b.update(dif=d,dea=s,hist=d-s if s is not None else None,rsi=r,rsi6=fast)
    rows=rows[len(prefix):]
    mark_divergences(rows,5)
    return rows


def divergence(rows,key,minutes=1):
    for i in range(len(rows)-1,0,-1):
        if (parse_time(rows[i]['time'])-parse_time(rows[i-1]['time'])!=timedelta(minutes=minutes)
                or rows[i].get('session')!=rows[i-1].get('session')):
            rows=rows[i:]
            break
    title={'dif':'MACD','rsi':'RSI(14)','rsi6':'RSI(6)'}[key]+' 背离'
    matches=[]
    for field,sign,label in [('high',1,'顶背离'),('low',-1,'底背离')]:
        indices=pivots(rows,field)
        if len(indices)<2: continue
        a,b=indices[-2:]
        if len(rows)-1-b>15 or b-a<3: continue
        first,last=rows[a],rows[b]
        if opposed(first,last,field,key,sign):
            confirmed=parse_time(rows[b+2]['time']).astimezone(ET)+timedelta(minutes=minutes)
            fact=(f"{label} · 拐点 {first['time'][11:16]} → {last['time'][11:16]}，"
                  f"{confirmed:%H:%M} ET 收盘确认。价格 {first[field]:.2f} → {last[field]:.2f}，"
                  f"指标 {first[key]:.3f} → {last[key]:.3f}。")
            matches.append((b,label,fact))
    if matches:
        matches.sort(key=lambda match:match[0],reverse=True)
        latest,label,_=matches[0]
        if len(matches)==2 and matches[1][0]==latest:
            label='顶底背离同时确认'
        return card(title,label,*(fact for _,_,fact in matches)) | {'anchor':rows[latest]['time']}
    return card(title,'未出现已确认背离' if len(rows)>=7 else '日内拐点数据不足',
                f'比较连续 {minutes} 分钟 K 线中最近两个同侧价格拐点，两侧各等 2 根；最新拐点限最近 15 根。')


def rsi_cards(rows,period,lower,minutes):
    key='rsi6' if period==6 else 'rsi'
    current=rows[-1].get(key) if rows else None
    state=('预热不足' if current is None else '超卖' if current<lower else '超买' if current>70 else '观察区间内')
    return {'rsi':card(f'RSI({period})',f'{current:.3f} · {state}' if current is not None else state,
                       f'Wilder 平滑。低于 {lower} 为超卖，高于 70 为超买。超卖和底背离分别判断。')
                  | dict(value=current,oversold=lower),
            'rsi_div':divergence(rows,key,minutes)}


def session_indicators(bars,summary,period,lower):
    """Five-minute session snapshot. Only oscillator warm-up spans sessions."""
    rows=[dict(b) for b in bars if b['session']==summary['id'] and b.get('complete') is not False]
    if not rows: return {}
    volume=turnover=0
    expected=parse_time(summary['start'])
    complete=True
    for b in rows:
        stamp=parse_time(b['time'])
        complete=complete and stamp==expected
        expected=stamp+timedelta(minutes=5)
        volume+=b['volume']
        turnover+=(b['high']+b['low']+b['close'])/3*b['volume']
        b['vwap']=turnover/volume if complete and volume else None
    last=rows[-1]
    def fmt(key):
        return f"{last[key]:.3f}" if last.get(key) is not None else '预热不足'
    structure=replay(rows,minutes=5)
    items={'price':card('时段价格',f"{last['close']:.2f}",f"已收到 {len(rows)} 根五分钟线，累计成交 {volume:,.0f} 股。"),
           'vwap':card('时段 VWAP（估算）',f"{last['vwap']:.2f}" if last['vwap'] is not None else
                       ('行情有缺口' if not complete else '暂无成交量'),'从该时段开始，用每根五分钟线的典型价按成交量加权。') | {'value':last['vwap']},
           'channel':structure['channel'],'platform':structure['platform'],
           'macd':card('MACD (12,26,9)',f"DIF {fmt('dif')} · DEA {fmt('dea')}",f"柱值 {fmt('hist')}。使用连续的全时段五分钟线预热。"),
           'macd_div':divergence(rows,'dif',5),**rsi_cards(rows,period,lower,5)}
    if structure['events']:
        items['platform_latest']=dict(structure['events'][-1],title='最近一次时段平台事件')
    return items


def minute_series(bars):
    if not bars: return []
    starts=[0]
    for i in range(1,len(bars)):
        prev,cur=bars[i-1]['time'],bars[i]['time']
        if cur[:10]==prev[:10]:
            gap=parse_time(cur)-parse_time(prev)!=timedelta(minutes=1)
        else:
            session=bounds(cur[:10])
            last=bounds(prev[:10])
            gap=(not session or not last or parse_time(cur)!=session[0]
                 or parse_time(prev)+timedelta(minutes=1)!=last[1]
                 or str(calendar().next_session(prev[:10]).date())!=cur[:10])
        if gap: starts.append(i)
    dif,signal,rsi,rsi6=[],[],[],[]
    for start,end in zip(starts,starts[1:]+[len(bars)]):
        prices=[b['close'] for b in bars[start:end]]
        segment,dea,rs,fast=momentum_values(prices)
        dif.extend(segment)
        signal.extend(dea)
        rsi.extend(rs)
        rsi6.extend(fast)
    day=None
    total=volume=0
    rows=[]
    breaks=set(starts)
    for i,b in enumerate(bars):
        if i in breaks: segment_start=i
        if b['time'][:10]!=day:
            day=b['time'][:10]
            total=volume=0
            session=bounds(day)
            expected=session[0] if session else None
            complete=True
        stamp=parse_time(b['time'])
        complete=complete and stamp==expected
        expected=stamp+timedelta(minutes=1)
        total+=mean((b['high'],b['low'],b['close']))*b['volume']
        volume+=b['volume']
        prev_vol=sum(row['volume'] for row in bars[i-20:i]) if i-segment_start>=20 else 0
        rows.append(b|{'volume_ratio20':b['volume']*20/prev_vol if prev_vol else None,
                       'vwap':total/volume if complete and volume else None,'session_complete':complete,'dif':dif[i],'dea':signal[i],
                       'hist':dif[i]-signal[i] if signal[i] is not None else None,'rsi':rsi[i],'rsi6':rsi6[i]})
    return rows


def intraday(bars):
    if not bars: return {},[]
    rows=[r for r in minute_series(bars) if r['time'][:10]==bars[-1]['time'][:10]]
    mark_divergences(rows,1)
    volume=sum(r['volume'] for r in rows)
    latest=rows[-1]
    def value(k):
        return '预热不足' if latest[k] is None else f'{latest[k]:.3f}'
    cards={'price':card('分时价格',f'{latest["close"]:.2f}',f'已收到 {len(rows)} 根常规时段收盘分钟线，合计成交 {volume:,.0f} 股。'),
           'vwap':card('分时 VWAP',value('vwap') if latest['session_complete'] and volume else
                       '当日尚无成交量' if latest['session_complete'] else '分钟线有缺口',
                       '从开盘逐分钟累加典型价 (H+L+C)/3 与成交量。缺少分钟线时暂停显示，补齐后恢复。'),
           'macd':card('MACD (12,26,9)',f"DIF {value('dif')} · DEA {value('dea')}",f"柱值 DIF−DEA {value('hist')}；连续行情跨交易日预热，缺线后重新累计。"),
           'rsi':card('RSI (14)',value('rsi'),'Wilder 平滑。70 / 30 为观察区间。'),
           'macd_div':divergence(rows,'dif'),'rsi_div':divergence(rows,'rsi')}
    return cards,rows


def long_term(daily):
    if len(daily)<220: return {'timing':card('长线入场观察','至少需要 220 根已收盘日线')}
    prices=[b['close'] for b in daily]
    current=prices[-1]
    ma50,ma200=sma(prices,50),sma(prices,200)
    prior200=sma(prices[:-20],200)
    up=current>ma200 and ma50>ma200 and ma200>prior200
    unit=atr(daily[:-1])
    prior50=sma(prices[:-1],50)
    pull=daily[-1]['low']<=prior50+unit*0.5 and daily[-1]['high']>=prior50-unit*0.5 and current>prior50 and current>prices[-2]
    high=max(b['high'] for b in daily[-61:-1])
    timing='长期趋势未确认'
    if up:
        timing='趋势成立 · 等待时机'
        if current>high:
            timing='趋势内突破'
        elif pull:
            opening,low=daily[-1]['open'],daily[-1]['low']
            if prices[-2]<prior50:
                timing='趋势内跳空重上均线' if opening>prior50 else '趋势内重新站上均线'
            elif prices[-2]>prior50 and opening<prior50:
                timing='趋势内跳空跌破后收回'
            elif prices[-2]>prior50 and low<prices[-2]:
                timing='趋势内从上方回踩转强'
            else:
                timing='趋势内均线附近走强'
    return {'ma50':card('50 日均线',f'{ma50:.2f}',f'最新收盘 {current:.2f}。'),
            'ma200':card('200 日均线',f'{ma200:.2f}',f'20 个交易日前 {prior200:.2f}。'),
            'timing':card('长线入场观察',timing,
            f'趋势要求收盘及 MA50 高于 MA200，且 MA200 高于 20 日前。当前收盘 {current:.2f}。',
            f'昨日 MA50 {prior50:.2f}，观察区 {prior50-unit*.5:.2f}–{prior50+unit*.5:.2f}。昨收 {prices[-2]:.2f}，今开 {daily[-1]["open"]:.2f}，最低 {daily[-1]["low"]:.2f}。按来向区分回踩与重新站上，触区后须收于均线和昨收上方。60 日突破参考高点 {high:.2f}。',
            f'收盘跌破 MA200（{ma200:.2f}）时重评。该规则描述价格条件，历史分组结果可在「关于」的验收报告中查看。')}


def fundamentals(record):
    if not record.get('equity_valid'): return {'overview':card('基本面','无普通股估值数据','ETF 等标的不适用公司每股盈利指标。')}
    fields=[('pe_ttm_ratio','滚动市盈率','倍'),('pb_ratio','市净率','倍'),('earning_per_share','每股盈利',''),
            ('dividend_ratio_ttm','过去一年股息率','%'),('total_market_val','总市值','')]
    cards={}
    for key,title,suffix in fields:
        v=record.get(key)
        if not isinstance(v,(float,int)) or not isfinite(v): continue
        text=f'{v/1e9:,.2f} 十亿' if key=='total_market_val' else f'{v:,.2f}{suffix}'
        cards[key]=card(title,text,'moomoo 普通股快照，币种及口径依标的披露。')
    pe=record.get('pe_ttm_ratio')
    if 'pe_ttm_ratio' in cards:
        cards['pe_ttm_ratio']['facts'].append('市盈率为零或负时，盈利倍数估值的解释力有限。' if pe<=0 else f'滚动盈利收益率约 {100/pe:.2f}%（市盈率倒数）。')
    cards['overview']=card('基本面概览','盈利倍数可比较' if 'pe_ttm_ratio' in cards and pe>0 else '盈利倍数参考有限',
                           '本页提供当前估值、盈利和分红快照；比较估值需结合同行、增长和现金流。快照时间为行情更新时间。')
    return cards


class StudyFeed:
    def __init__(self,engine):
        self.engine=engine
        self.guard=Lock()
        self.locks={}
        self.cache={}
        self.level_cache={}

    def cross_levels(self,code,now):
        key=(code,expected_last_close('5m',now))
        with self.guard:
            saved=self.level_cache.get(key)
            if saved and monotonic()<saved[0]: return saved[1]
        frames=closed_frames(lambda t:self.engine.store.bars(code,t),now)
        zones=ranked_zones(frames,{tf:geometry(rows) for tf,rows in frames.items()},now)
        with self.guard:
            if len(self.level_cache)>=64: self.level_cache.clear()
            self.level_cache[key]=(monotonic()+30,zones)
        return zones

    def external(self,code,now,section):
        port=self.engine.store.settings()['port']
        key=(code,port,section)
        minute=section=='intraday'
        version=expected_last_close('1m',now) if minute else None
        with self.guard:
            lock=self.locks.setdefault(key,Lock())
        with lock:
            saved=self.cache.get(key)
            if saved and saved[0]==version and monotonic()<saved[1]:
                return saved[2]
            client=MoomooProvider()
            data={'minute':[],'fund':{},'errors':{}}
            try:
                client.connect(port)
                if minute:
                    day=version.astimezone(ET).date().isoformat()
                    previous=calendar().previous_session(day).date().isoformat()
                    bars=client.history(code,'1m',start=previous,end=day)
                    data['minute']=completed(bars,'1m',now)
                else:
                    ret,frame=client.ctx.get_market_snapshot(['US.'+code])
                    if ret!=client.mm.RET_OK: raise ValueError(str(frame))
                    row=frame.to_dict('records')[0]
                    data['fund']=fundamentals(row)
                    data['fund_time']=str(row.get('update_time') or now.astimezone(ET).isoformat())
            except Exception as exc: data['errors'][section]=str(exc)[:180]
            finally: client.close()
            if not minute:
                annual,note=financials(self.engine.store,code,now)
                data['fund'].update(annual)
                if annual and not data.get('fund_time'):
                    data['fund_time']=now.astimezone(ET).date().isoformat()
                if note:
                    data['errors'][section]=' · '.join(filter(None,[data['errors'].get(section),note]))
            ttl=30 if data['errors'] else 300 if minute else 900
            if minute and not data['errors'] and (not data['minute'] or bar_end(data['minute'][-1],'1m')<version):
                ttl=5
            self.cache[key]=(version,monotonic()+ttl,data)
            return data

    def read(self,code,tf,section='all'):
        now=now_utc()
        result={'symbol':code,'tf':tf,'sections':{},'times':{},'errors':{},'candles':[],'lines':[],
                'minutes':[],'minute_gaps':0,'expected_minute':expected_last_close('1m',now).astimezone(ET).isoformat(),
                'expected_daily':expected_last_close('1D',now).astimezone(ET).isoformat()}
        def stamp(bars,period):
            if bars: return bar_end(bars[-1],period).astimezone(ET).isoformat()
        if section in ('structure','longterm','all'):
            if section!='structure':
                daily=completed(self.engine.store.bars(code,'1D'),'1D',now)
                result['sections']['longterm']=long_term(daily)
                result['times']['longterm']=stamp(daily,'1D')
            if section!='longterm':
                self.structure(result,code,tf,now)
        if section in ('intraday','all'):
            if section=='intraday': result['cross_levels']=self.cross_levels(code,now)
            ext=self.external(code,now,'intraday')
            intr,points=intraday(ext['minute'])
            overlay=replay(points)
            if points:
                intr.update(channel=overlay.pop('channel'),platform=overlay.pop('platform'))
                if overlay['events']:
                    recent=overlay['events'][-1]
                    intr['platform_latest']=dict(recent,title='最近一次平台提醒')
            result['intraday_overlay']=overlay
            result['sections']['intraday']=intr
            result['times']['intraday']=stamp(ext['minute'],'1m')
            result['minutes']=points
            result['errors'].update(ext['errors'])
            if points:
                final=parse_time(points[-1]['time'])
                result['minute_score']=minute_score(points,len(points)-1)
                count=int((final-bounds(points[-1]['time'][:10])[0]).total_seconds()//60)+1
                result['minute_gaps']=max(0,count-len({b['time'] for b in points}))
        if section in ('fundamental','all'):
            ext=self.external(code,now,'fundamental')
            result['sections']['fundamental']=ext['fund']
            result['times']['fundamental']=ext.get('fund_time')
            result['errors'].update(ext['errors'])
        return result

    def structure(self,result,code,tf,now):
        frames=closed_frames(lambda t:self.engine.store.bars(code,t),now)
        bars=frames[tf]
        studies={t:geometry(rows) for t,rows in frames.items()}
        structure,lines=studies[tf]
        zones=ranked_zones(frames,studies,now)
        result['cross_levels']=zones
        levels=[f"{z['side']} #{z['priority']} · {z['low']:.2f}–{z['high']:.2f} · {z['tf']} {z['strength']} · 距收盘 {z['distance']:+.2f}% · {'、'.join(z['periods'])}"
                for z in zones if z['priority']<=3 or z['near']]
        structure={'levels':card('跨周期关键位','周期优先 · 另列最近两档',
            '先按最高周期，再按重合周期数、该周期独立测试次数、距现价远近排序。',*levels),**structure}
        result.update(candles=bars[-300:],lines=lines)
        result['sections']['structure']=structure
        result['times']['structure']=bar_end(bars[-1],tf).astimezone(ET).isoformat() if bars else None
        if not bars or bar_end(bars[-1],tf)<expected_last_close(tf,now):
            result['errors']['structure']=getattr(self.engine,'history_errors',{}).get((code,tf),'等待最新已收盘行情')
