"""Versioned daily market evidence. Every rolling window ends on or before the scored close."""
import numpy as np
import pandas as pd

from .market_sources import AGES, HY, IG, INDEXES, SECTORS

from .market_config import BANDS, RULES, TITLES, VERSION, WEIGHTS


def ramp(series,band):
    low,high=BANDS[band]
    return ((series-low)/(high-low)).clip(0,1)


def average(*items):
    # Require every named component. Missing components remain unknown weight.
    return sum(items)/len(items)


def rank(series,window=252):
    return series.rolling(window,min_periods=window).rank(pct=True)


def number(v):
    if pd.isna(v) or not np.isfinite(v): return None
    return round(float(v),4)


class MarketModel:
    def __init__(self,etfs,breadth,vol,vintages):
        self.days=pd.DatetimeIndex(sorted(etfs['SPY']))
        self.labels=self.days.strftime('%Y-%m-%d').tolist()
        self.empty=pd.Series(np.nan,index=self.days)
        self.dims={k:[] for k in WEIGHTS}
        self.features={}
        self.performance={}
        self.macro_raw={}
        self.breadth=breadth
        self.etfs=etfs
        self.vol=vol
        self.vintages=vintages
        self.build()

    def series(self,mapping):
        s=pd.Series(mapping,dtype=float)
        s.index=pd.to_datetime(s.index)
        return s.reindex(self.days)

    def dimension(self,key,name,source,date,rule,*pieces,**raw):
        """Each piece carries its own maximum share. Correlated signals share the group budget."""
        weight=WEIGHTS[key][len(self.dims[key])]
        frame=pd.concat([p.clip(0,1) for p in pieces],axis=1)
        coverage=frame.notna().sum(axis=1)*weight/len(pieces)
        points=frame.sum(axis=1)*weight/len(pieces)
        self.dims[key].append(dict(name=name,weight=weight,source=source,date=date,rule=rule,
                                   p=points,c=coverage,raw=raw))

    def build(self):
        idx=self.days
        day=pd.Series(self.labels,index=idx)
        archive='逐日行情档案 / 最近交易日 moomoo'
        self.prices=pd.DataFrame.from_dict(self.etfs['SPY'],orient='index',columns=['open','high','low','close','volume'])
        self.prices.index=pd.to_datetime(self.prices.index)
        self.prices=self.prices.reindex(idx)
        o,h,l,c,v=(self.prices[k] for k in self.prices)
        prev=c.shift()
        tr=pd.concat([h-l,(h-prev).abs(),(l-prev).abs()],axis=1).max(axis=1)
        atr=tr.rolling(14).mean().shift().replace(0,np.nan)
        ma={n:c.rolling(n).mean() for n in (20,50,200)}
        z={n:(c-a)/atr for n,a in ma.items()}
        ema={n:c.ewm(span=n,adjust=False,min_periods=n).mean() for n in (5,10,12,20,26)}
        ret=c.pct_change(fill_method=None)
        volratio=v/v.rolling(20).mean().shift()
        span=(h-l).replace(0,np.nan)
        closepos=(c-l)/span
        draw=c/c.rolling(63).max()-1
        peak=c.rolling(252).max()
        self.features.update({'SPY回撤%':100*(c/peak-1),'回撤交易日':c.rolling(252).apply(lambda a:np.argmax(a[::-1]),raw=True),
                              **{f'MA{n}偏离ATR':s for n,s in z.items()}})
        panel=pd.DataFrame({s:self.series({d:r[3] for d,r in self.etfs.get(s,{}).items()}) for s in INDEXES+SECTORS})
        self.performance={n:panel.pct_change(n,fill_method=None)*100 for n in (1,5,10,20)}
        q=panel.QQQ
        self.features['QQQ回撤%']=100*(q/q.rolling(252).max()-1)
        ratio=panel.RSP/c
        rel={n:100*ratio.pct_change(n,fill_method=None) for n in (5,10,20)}
        slope=100*np.log(ratio).rolling(10).apply(lambda x:np.dot(np.arange(10)-4.5,x)/82.5,raw=True)
        self.features['等权相对10日%']=rel[10]
        fields='members n20 n50 n200 a20 a50 a200 adv declines pairs nyear highs lows'.split()
        b=pd.DataFrame.from_dict(self.breadth,orient='index').reindex(columns=fields).sort_index()
        b.index=pd.to_datetime(b.index)
        b=b.reindex(idx)
        bd=day.where(b.members.notna()).ffill(limit=RULES['breadth_lag'])
        self.breadth_date=bd
        sufficient=lambda n:b[n]/b.members>=RULES['breadth_coverage']
        pct={n:b['a'+str(n)].where(sufficient('n'+str(n))) for n in (20,50,200)}
        ad=(b.adv-b.declines).where(sufficient('pairs'))
        adline=ad.cumsum()
        lows=(100*b.lows/b.nyear).where(sufficient('nyear'))
        highs=(100*b.highs/b.nyear).where(sufficient('nyear'))
        share=(100*b.adv/b.pairs).where(sufficient('pairs'))
        self.breadth_fields=dict(MA20=pct[20],MA50=pct[50],MA200=pct[200],上涨家数=b.adv,下跌家数=b.declines,
                                 新高家数=b.highs,新低家数=b.lows,AD累计=adline,成分数=b.members,有效年度样本=b.nyear)
        self.features['广度MA50%']=pct[50].ffill(limit=1)
        breadth_source='标普500逐日成员 × 当日有效复权收盘；新高低为252日收盘纪录'
        def delayed(s):
            # Carry only an absent session. Preserve an observed session's missing components.
            return s.reindex(pd.to_datetime(bd)).set_axis(idx)
        vx=self.series(self.vol.get('VIX',{}))
        v3=self.series(self.vol.get('VIX3M',{}))
        vr=vx/v3
        self.features.update({'VIX':vx,'VIX五日变化':vx.diff(5),'VIX/VIX3M':vr})
        def macro(code):
            records=self.vintages.get(code,{})
            cols=['value','date','rank','d1','d5','d10','d20','growth','prior_growth','quarter','growth4','change3','growth13','peak10','provider']
            df=pd.DataFrame.from_dict(records,orient='index').reindex(columns=cols)
            df['vintage']=df.index
            df.index=pd.to_datetime(df.index)+pd.Timedelta(days=1)
            df=df.sort_index().reindex(idx,method='ffill')
            obs=pd.to_datetime(df.date)
            if code in ('UNRATE','PCEPI','PCEPILFE','CPIAUCSL','CPILFESL'):
                obs=obs+pd.offsets.MonthEnd(0)
            if code=='GDPC1':obs=obs+pd.offsets.QuarterEnd(0)
            fresh=(idx.to_series()-obs).dt.days.le(AGES[code])
            df['fresh']=fresh
            self.macro_raw[code]=df
            valid=df.where(fresh)
            for k in cols:
                if k not in ('date','provider'):valid[k]=pd.to_numeric(valid[k])
            return valid
        m={code:macro(code) for code in AGES}
        hy=m[HY]
        vix_source='Cboe · VIX、VIX3M 隐含波动率指数'
        self.features.update({'高收益利差百分点':hy.value,'高收益利差10日bp':100*hy.d10,
                              '10年实际收益率':m['DFII10'].value,'核心CPI同比':m['CPILFESL'].growth,
                              '政策利率20期变化':m['DFF'].d20})
        credit=ramp(hy.d10*100,'oas_10d_bp')
        high=(hy['rank']>=RULES['credit_rank'])|(hy.value>=RULES['credit_high'])
        shrinking=(hy.peak10-hy.value>=RULES['credit_repair']-1e-9)|(hy.d10<=-.15)
        widening=(hy.d5>.05)&(hy.d10>RULES['credit_expand'])
        credit_points=pd.Series(np.select([high&widening,high&shrinking,high,hy.d5>=RULES['credit_expand']],[0,15,8,5],default=15),index=idx)
        credit_points=credit_points.where(hy[['rank','d5','d10','peak10']].notna().all(axis=1))
        add=self.dimension
        add('top','上涨偏离',archive,day,'MA20/50偏离1至3 ATR、20日涨幅过去252日分位75至98及上涨加速分组计分',
            average(ramp(z[20],'ma20_stretch'),ramp(z[50],'ma50_stretch')),ramp(rank(c.pct_change(20)),'rally_rank'),
            ramp((c.diff(5)-c.diff(5).shift(5))/atr,'acceleration'),偏离20=z[20],偏离50=z[50])
        hi=h.rolling(10).max().shift()
        lo=l.rolling(10).min().shift()
        failed=ramp((hi-c)/atr,'failed_breakout').where(h>=hi,0)
        add('top','前高突破与回落',archive,day,'冲破前10日高点却收回、上影与5日动量衰减取组内均值',
            failed,ramp((h-pd.concat([o,c],axis=1).max(axis=1))/span,'upper_wick'),
            ramp(-c.diff(5).diff(5)/atr,'slowdown'),前高=hi,收盘=c)
        rising=ramp(c.pct_change(10),'spy_rise')
        top_breadth=average(ramp(-pct[20].diff(10),'above20_loss'),ramp(-pct[50].diff(10),'above50_loss'),ramp(-pct[200].diff(10),'above200_loss'))
        add('top','市场广度背离',breadth_source,bd,'SPY近10日上涨，同时均线上方占比、A/D线或新高比例走弱',
            delayed(rising*top_breadth),delayed(rising*ramp(-adline.diff(10),'ad_loss')),delayed(rising*ramp(-highs.diff(10),'new_high_loss')),
            MA20占比=delayed(pct[20]),MA50占比=delayed(pct[50]))
        # The shared participation block is limited to 30 when both proxies are elevated.
        add('top','等权落后',archive,day,'5/10/20日比值跌幅及10日对数斜率；集中度恶化但AD线未下行时，与广度合计最多30分',
            average(ramp(-rel[5],'equal_5'),ramp(-rel[10],'equal_10'),ramp(-rel[20],'equal_20'),ramp(-slope,'equal_slope')),
            相对5日=rel[5],相对10日=rel[10],相对20日=rel[20],每日斜率=slope)
        group=self.dims['top']
        # Deduct only overlapping evidence, preserving a theoretical 100 when both
        # independent dimensions can be established. Apply the cap only when signals
        # describe the same broad concentration (weak MA breadth and weak RSP).
        overlap=(top_breadth>.5)&(rel[10]<0)&(adline.diff(10)>=0)
        group[-1]['p']=group[-1]['p'].where(~overlap,np.minimum(group[-1]['p'],(30-group[-2]['p']).clip(lower=0)))
        add('top','波动率异常',vix_source,day,'上涨中VIX抬升、近期低点上移、短中期限比值升高',
            rising*ramp(vx.diff(5),'vix_change'),ramp(vx.rolling(5).min().diff(5),'vix_floor'),
            average(ramp(vr,'term_level'),ramp(vr.diff(5),'term_change')),VIX=vx,VIX3M=v3,比值=vr)
        add('top','信用市场恶化','ALFRED · '+HY,hy.date,'利差5/10/20期扩大及历史高分位；1个百分点=100bp',
            average(ramp(hy.d5*100,'oas_5d_bp'),credit,ramp(hy.d20*100,'oas_20d_bp')),
            average(ramp(hy['rank'],'oas_rank'),ramp(hy.d5*2-hy.d10,'oas_acceleration')),
            利差=hy.value,五期bp=100*hy.d5,十期bp=100*hy.d10,二十期bp=100*hy.d20)
        add('top','放量滞涨',archive,day,'成交量相对前20日均量连续打分，结合日内收盘位置与下跌日占量',
            ramp(volratio,'distribution_volume')*(1-closepos),ramp(v.where(ret<0,0).rolling(5).sum()/v.rolling(5).sum(),'down_share'),量比=volratio)
        add('bottom','恐慌与投降',archive+'、Cboe、成分广度',day,'回撤落入过去一年低分位、放量下跌、VIX冲高、广度极弱',
            1-rank(draw),1-rank(q/q.rolling(63).max()),ramp(volratio,'panic_volume')*ramp(-ret,'panic_return'),
            ramp(vx/vx.rolling(20).min()-1,'vix_spike'),delayed(average(ramp(-pct[20],'oversold'),ramp(lows,'new_lows'))),
            SPY回撤=draw*100,VIX=vx)
        floor=l.rolling(13).min().shift(3)
        reclaim=(l<floor)&(c>floor)
        retest=(l>=floor)&((l-floor)<=.75*atr)&(v<v.rolling(20).mean().shift())&(c>o)
        dif=ema[12]-ema[26]
        # Radius-two pivots only enter the series two sessions after the extremum.
        def swings(s,top):
            a=s.shift(2)
            ok=pd.Series(True,index=idx)
            for n in (0,1,3,4):ok &= (a>s.shift(n) if top else a<s.shift(n))
            points=a[ok]
            return points.reindex(idx).ffill(),points.shift().reindex(idx).ffill(),ok
        last_h,prior_h,_=swings(h,True)
        last_l,prior_l,pivot_low=swings(l,False)
        gain=ret.clip(lower=0).ewm(alpha=1/14,adjust=False).mean()
        loss=(-ret.clip(upper=0)).ewm(alpha=1/14,adjust=False).mean()
        rsi=100*gain/(gain+loss)
        at_low=rsi.shift(2)[pivot_low]
        divergence=(at_low.diff()>0).reindex(idx).ffill(limit=5).eq(True)&(last_l<prior_l)
        add('bottom','低位承接与结构',archive,day,'缩量回踩、跌破后收回及下影同组取强；动能背离或MACD修复同组封顶',
            pd.concat([reclaim.astype(float),retest.astype(float),ramp(closepos,'close_recovery')*ramp((pd.concat([o,c],axis=1).min(axis=1)-l)/span,'lower_wick')],axis=1).max(axis=1),
            pd.concat([divergence.astype(float),ramp(dif.diff(3)/atr,'dif_turn')],axis=1).max(axis=1),
            前低=floor,最低=l,收盘=c,跌破后收回=reclaim.astype(int),缩量回踩=retest.astype(int),RSI=rsi)
        add('bottom','广度改善',breadth_source,bd,'比较10日前新低占比与MA20参与率；5日上涨占比从40%跨至60%为广度突增',
            delayed(ramp(pct[20].diff(10),'participation_ma20')),delayed(ramp(adline.diff(5),'ad_gain')),
            delayed(ramp(-lows.diff(10),'lows_contract')*ramp(-draw,'pullback_depth')),
            delayed(ramp(share.rolling(5).mean(),'thrust_level')*ramp(55-share.rolling(5).mean().shift(5),'thrust_change')),
            上涨占比=delayed(share),新低占比=delayed(lows))
        add('bottom','波动率修复',vix_source,day,'VIX从10日峰值回落、近3日下降比例，以及VIX/VIX3M回落并恢复低于1',
            ramp(1-vx/vx.rolling(10).max(),'vix_repair'),vx.diff().lt(0).astype(float).rolling(3).mean().where(vx.notna()),
            average(ramp(-vr.diff(5),'term_repair'),ramp(1.05-vr,'term_normal')),VIX=vx,VIX3M=v3,比值=vr)
        add('bottom','信用稳定','ALFRED · '+HY,hy.date,'≥5个百分点或过去252期第75分位为高位；低稳15，高位收窄15、止扩8、持续扩大0，低位5期扩大10bp得5',
            credit_points/15,利差百分点=hy.value,五期bp=100*hy.d5,十期bp=100*hy.d10,分位=100*hy['rank'])
        sectors=self.performance[5][list(SECTORS)]
        participation=sectors.gt(0).where(sectors.notna()).mean(axis=1).where(sectors.count(axis=1)>=7)
        basket=self.performance[5][list(INDEXES)]
        add('bottom','跨指数和行业参与',archive,day,'七个以上行业有效，结合行业上涨占比、指数参与和SOXX相对表现改善',
            ramp(participation,'sector_share'),ramp(basket.gt(0).where(basket.notna()).mean(axis=1).where(basket.count(axis=1)>=3),'index_share'),
            ramp((basket.SOXX-basket.SPY).diff(5),'chips_relative'),行业参与率=participation*100)
        self.retests={}
        for key,sign in [('bull',1),('bear',-1)]:
            for n in (5,10,20):
                add(key,f'EMA{n}位置',archive,day,'收盘到均线的有向距离：−0.25至+0.75 ATR线性计分',
                    ramp(sign*(c-ema[n])/atr,'ema_distance'),收盘=c,均线=ema[n])
            add(key,'均线排列与斜率',archive,day,'EMA5/10排列、EMA5三日斜率共用15分',
                average(ramp(sign*(ema[5]-ema[10])/atr,'ema_order'),ramp(sign*ema[5].diff(3)/atr,'ema_slope')),EMA5=ema[5],EMA10=ema[10])
            add(key,'局部高低点',archive,day,'左右各两日确认拐点，两个高点和两个低点分别按有向变化0至1 ATR计分',
                ramp(sign*(last_h-prior_h)/atr,'higher_high'),ramp(sign*(last_l-prior_l)/atr,'higher_low'),
                已确认高点=last_h,上个高点=prior_h,已确认低点=last_l,上个低点=prior_l)
            add(key,'量价确认',archive,day,'五日同向成交量占比45%至75%，结合当日量比和同向实体',
                ramp(v.where(ret*sign>0,0).rolling(5).sum()/v.rolling(5).sum(),'direction_volume'),
                ramp(volratio,'trend_volume')*ramp(sign*(c-o)/atr,'body_size'),量比=volratio)
            level=last_h if sign==1 else last_l
            crossed=(sign*(c-level)>0)&(sign*(c.shift()-level)<=0)
            fixed=level.where(crossed).shift().ffill(limit=10)
            touch=l if sign==1 else h
            self.retests[key]=((touch-fixed).abs()<=.35*atr)&(sign*(c-fixed)>0)
        self.macro_dimensions(m,day)
        self.prices['reference_top']=h.rolling(20).max()
        self.prices['reference_bottom']=l.rolling(20).min()
        self.prices['draw']=draw
        self.prices['rally']=c/c.rolling(63).min()-1
        self.prices['break_low']=c<lo
        self.prices['break_high']=c>hi
        self.prices['short']=np.sign(c-ema[5])
        self.prices['medium']=np.sign(ma[20].diff(5))
        self.scores={k:pd.DataFrame({'score':sum(d['p'] for d in dims),'coverage':sum(d['c'] for d in dims)}) for k,dims in self.dims.items()}

    def macro_dimensions(self,m,day):
        source='联储已发布历史版本 · 具体系列与日期见宏观数据'
        def add(name,rule,pieces,codes):
            self.dimension('macro',name,source,day,rule,*pieces,**{k:m[k].value for k in codes})
        inflation=['CPIAUCSL','CPILFESL','PCEPI','PCEPILFE']
        add('通胀压力','同比2%至6%与近三期通胀加速度各占一半',
            [average(ramp(m[k].growth,'inflation_level'),ramp(m[k].growth-m[k].prior_growth,'inflation_change')) for k in inflation],inflation)
        add('货币政策','政策利率水平及方向、实际利率、曲线倒挂与市场预期',
            [average(ramp(m['DFF'].value,'policy_level'),ramp(m['DFF'].d20,'policy_change')),ramp(m['DFII10'].value,'real_yield'),
             ramp(m['DGS2'].value-m['DGS10'].value,'inversion'),self.empty],['DFF','DFII10','DGS2','DGS10'])
        add('流动性与金融条件','NFCI绝对值和近期方向，与联储资产负债表13周收缩分组',
            [average(ramp(m['NFCI'].value,'conditions_level'),ramp(m['NFCI'].change3,'conditions_change')),ramp(-m['WALCL'].growth13,'liquidity_contraction')],['NFCI','WALCL'])
        add('信用风险','高收益与投资级利差的绝对水平及变化分别计分',
            [average(ramp(m[k].value,band),ramp(m[k].d20,'credit_change')) for k,band in [(HY,'hy_level'),(IG,'ig_level')]],[HY,IG])
        add('经济与盈利','失业率上行、初请增长、实际GDP环比收缩、盈利预期下修',
            [ramp(m['UNRATE'].change3,'jobless_change'),ramp(m['ICSA'].growth13,'claims_growth'),ramp(-m['GDPC1'].quarter,'gdp_contraction'),self.empty],['UNRATE','ICSA','GDPC1'])

    def details(self,i,key):
        result=[]
        for dim in self.dims[key]:
            d=dim['date'].iat[i]
            result.append(dict(name=dim['name'],points=number(dim['p'].iat[i]) if dim['c'].iat[i]>0 else None,
                               weight=dim['weight'],coverage=number(dim['c'].iat[i]),source=dim['source'],
                               date=str(d) if pd.notna(d) else None,rule=dim['rule'],
                               raw={k:number(v.iat[i]) for k,v in dim['raw'].items()}))
        return result
