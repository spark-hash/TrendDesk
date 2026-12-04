'use strict';
(() => {
  const sections={structure:'多周期技术',intraday:'日内专区',fundamental:'基本面',longterm:'长线时机'};
  const colors=['var(--up)','var(--yellow)','var(--blue)','var(--purple)'];
  let section='structure', data=null, key='', generation=0, pending=false, last=0, visible=false;
  let refreshError='';
  let minuteOptionsOpen=false;
  let aiSeq=0, aiBusy=false, aiView=null;
  let aiSession='',lastMinutePause='';
  let period=updateView?.studyPeriod||'1D',windowSize=null,firstSlot=null,pan=null;
  window.currentStudyPeriod=()=>period;
  let tailSignature='';
  let minuteSignature='', projectedMinutes=[], projectedMomentum=[];
  const rsiPeriod=$('minute-rsi-period'),oversold=$('minute-oversold');
  rsiPeriod.value=localStorage.getItem('td-minute-rsi-period')==='14'?'14':'6';
  oversold.value=localStorage.getItem('td-minute-oversold')==='20'?'20':'30';
  const rsiKey=()=>rsiPeriod.value==='6'?'rsi6':'rsi';
  const rsiZone=value=>value<Number(oversold.value)?'超卖':value>70?'超买':'观察区间内';
  const rsiSettings=()=>new URLSearchParams({rsi_period:rsiPeriod.value,oversold:oversold.value});
  let timeline={origin:0,sessions:[]};
  window.minuteVolumeDate=()=>data?.symbol===selected&&section==='intraday'?timeline.date:null;
  let minuteGutter=0;
  const timeSlot=time=>intradayView.slot(time,timeline.origin,timeline.gap);
  const barSlot=b=>timeSlot(b.time)+(b.complete===false?0:intradayView.span(b)-1);
  const etClock=t=>new Date(t).toLocaleTimeString('en-GB',{timeZone:'America/New_York',hour:'2-digit',minute:'2-digit'});
  const barClock=b=>b.quoteTime?b.quoteTime.slice(11,19):b.complete===false?b.time.slice(11,16):etClock(Date.parse(b.time)+intradayView.span(b)*60000);
  let minutePointer=null;
  let quoteRequest=null,quoteSymbol='',quotePacket=null;
  const minutePage=()=>mode==='live'&&location.hash==='#intraday';
  function connectMinute(force=false){
    const code=minutePage()?selected:'';
    if(!force&&code===quoteSymbol)return;
    quoteRequest?.abort();
    quoteSymbol=code;quotePacket=null;
    if(!code)return;
    quoteRequest=intradayView.watchQuote(code,packet=>{
      if(code!==selected)return;
      quotePacket=packet;
      if(data?.symbol===selected&&section==='intraday')void sync();
    });
  }
  function liveMinute(){
    const item=current(), market=state?.market;
    if(minutePage()&&quotePacket?.symbol===selected){
      const {quote_time:stamp,price}=quotePacket;
      if(!quotePacket.connected||!quotePacket.open||!stamp||!Number.isFinite(price)||Date.now()-Date.parse(stamp)>120000)return null;
      return {time:stamp.slice(0,16)+':00'+stamp.slice(-6),quoteTime:stamp,close:price};
    }
    if(!stateReachable||!state.connected||!market?.open||mode!=='live'||state.selected!==selected||
       !item?.quote_fresh||!Number.isFinite(item.price)||!item.quote_time)return null;
    const stamp=item.quote_time;
    if(Date.now()-Date.parse(stamp)>120000||stamp.slice(0,10)!==market.et.slice(0,10)||stamp.slice(11,16)<'09:30'||Date.parse(stamp)>=Date.parse(market.close))return null;
    return {time:stamp.slice(0,16)+':00'+stamp.slice(-6),quoteTime:stamp,close:item.price};
  }
  window.activeStudyPeriod=()=>location.hash==='#studies'&&mode==='live'?period:'';
  function liveTail(){
    if(!stateReachable||mode!=='live'||state?.selected!==selected||data?.symbol!==selected||data?.tf!==period)return null;
    return state.study_tail?.tf===period?state.study_tail:state.timeframe===period?{bars:state.chart,error:state.chart_error}:null;
  }
  function chartCandles(){
    const rows=data?.candles||[],tail=liveTail()?.bars?.slice(-2);
    if(!tail?.length)return rows;
    const byTime=new Map(rows.map(b=>[b.time,b]));
    tail.forEach(b=>byTime.set(b.time,b));
    return [...byTime.values()].sort((a,b)=>a.time.localeCompare(b.time));
  }
  const selectedPatterns=new Set();
  const strengths=bindStrengthFilters('study','technical-lines','study-cross',render);
  const minuteIndex=()=>section==='intraday'?activeIndex():'';
  const minuteModel=()=>({symbol:section==='intraday'&&data?.symbol===selected?selected:null,index:minuteIndex(),tf:'1m',strengths,
    showCross:$('study-cross').checked,zones:data?.cross_levels});
  const minuteMA=dailyStudy.mount($('plot-tools'),'minute',minuteModel,()=>{if(section==='intraday'&&data?.minutes){minuteSignature='';drawMinutes()}},$('minute-averages'));
  const priceChart=createPriceChart($('study-candles'),$('study-price-info'),'study',()=>({
    symbol:data?.symbol===selected&&data.tf===period?selected:null,
    strengths,
    bars:data?.tf===period?chartCandles():[],tf:period,lines:data?.lines,zones:data?.cross_levels,
    canScore:mode==='live'&&!refreshError&&data?.symbol===selected&&data?.tf===period,
    showLines:$('technical-lines').checked,showCross:$('study-cross').checked,
    patterns:Object.entries(data?.sections.structure||{}).filter(([id,v])=>selectedPatterns.has(id)&&v.overlay)
  }));
  function viewport(total){
    const count=Math.min(total,windowSize??(section==='structure'?80:total));
    const maxStart=total-Math.max(1,Math.ceil(count*.2));
    return {count,start:Math.max(0,Math.min(maxStart,firstSlot??total-count))};
  }
  function resetView(){windowSize=null;firstSlot=null;pan=null}
  function zoom(total,factor,anchor=.5){
    const old=viewport(total);
    windowSize=Math.min(total,Math.max(Math.min(12,total),Math.round(old.count*factor)));
    firstSlot=Math.round(old.start+(old.count-windowSize)*Math.max(0,Math.min(1,anchor)));
    render();
  }
  const fieldMeaning={close:'分时价格（美元）',vwap:'常规盘累计成交量加权均价（美元）',volume:'该周期成交股数',
    dif:'MACD 快慢指数均线之差',dea:'DIF 的信号均线',hist:'MACD 柱 · DIF 与 DEA 的差值',rsi:'14 周期 RSI · 涨跌动量，范围 0–100',rsi6:'6 周期 RSI · 涨跌动量，范围 0–100'};
  const context=()=>[mode,selected,minuteIndex(),section,period].join('/');
  function resetAI(){
    aiSeq++; aiBusy=false; aiView=null; aiReading.show('study-answer',null);
  }
  function metricButton(id,label){
    return '<button class="text-button" data-study-ai="'+esc(id)+'"'+(aiBusy||refreshError?' disabled':'')+'>'+esc(label)+'</button>';
  }
  function plot(rows,fields,{lines=[],boxes=[],events=[],title,legend=[],range=null,minute=false}){
    const pricePlot=fields[0]==='close';
    const unit=minuteIndex()?'点':'美元';
    const rsiPlot=fields[0].startsWith('rsi');
    const oscillator=fields[0]==='dif'||rsiPlot;
    if(!projectedMinutes.length||!rows.length&&(!oscillator||!projectedMinutes.length))return '';
    const W=Math.max(160,$('study-chart').clientWidth),H=pricePlot?(W<600?315:400):100,L=10,T=pricePlot?24:10,B=22;
    const daily=dailyStudy.source(minuteModel());
    const axis=rows.map((b,i)=>minute?barSlot(b):i);
    const units=Math.max(1,barSlot(projectedMinutes.at(-1))+1),{count,start}=viewport(units);
    const indices=new Map(rows.map((b,i)=>[b.time,i]));
    const visible=axis.map((slot,i)=>slot>=start&&slot<start+count?i:-1).filter(i=>i>=0);
    const code=minuteIndex(),tail=rows[visible.at(-1)],grades=code?strengths.index:strengths.cross;
    const zones=!pricePlot?[]:code?indexReference.structural('minute',code,tail,
      intradayView.span(tail||{})===5?'5m':'1m',grades):$('study-cross').checked?timeline.zones||[]:[];
    const values=visible.flatMap(i=>fields.map(k=>rows[i][k]).filter(Number.isFinite));
    if(pricePlot)for(const i of visible)if(rows[i].vwapReference)values.push(rows[i].vwapReference.value);
    for(const [,t1,a,t2,b] of lines){
      const l=axis[indices.get(t1)],r=axis[indices.get(t2)];
      if(!(r>l)||r<start||l>=start+count)continue;
      for(const slot of [Math.max(l,start),Math.min(r,start+count-1)])values.push(a+(b-a)*(slot-l)/(r-l));
    }
    for(const box of boxes)if(axis[indices.get(box.end)]>=start&&axis[indices.get(box.start)]<start+count)values.push(box.bottom,box.top);
    if(!values.length&&!range)values.push(...rows.flatMap(b=>fields.map(k=>b[k]).filter(Number.isFinite)));
    if(!values.length&&!range&&!oscillator)return '';
    if(fields.includes('hist'))values.push(0);
    let low=range?range[0]:Math.min(...values),high=range?range[1]:Math.max(...values);
    if(low===high){const pad=Math.max(.001,Math.abs(low)*.002);low-=pad;high+=pad;}
    if(pricePlot){const pad=(high-low)*.08;low-=pad;high+=pad}
    const span=high-low||Math.max(0.01,Math.abs(low)*0.002);
    if(pricePlot){
      const inRange=p=>Number.isFinite(p)&&p>=low&&p<=high;
      const dayIndex=daily?.before(timeline.date);
      const hasMA=daily&&[...dailyStudy.enabled].some(n=>inRange(daily.mean(dayIndex,n)));
      const hasZones=zones.some(z=>grades.has(crossGrade(z))&&inRange(z.price));
      minuteGutter=hasZones||hasMA?levelGutter(W):0;
    }
    const gutter=minuteGutter,R=68+gutter,dx=(W-L-R)/count;
    const x=i=>L+(axis[i]+0.5-start)*dx,y=v=>T+(high-v)/span*(H-B-T);
    if(pricePlot&&indexComparison.enabled('minute'))indexComparison.draw('minute',selected,'minute',visible.map(i=>rows[i]),
      visible.map(i=>axis[i]+.5-start),count,{latest:visible.at(-1)===rows.length-1,quoteSlot:t=>timeSlot(t)-start+.5,cross:$('study-cross').checked,grades:strengths,channel:$('minute-channel').checked,boxes:$('minute-boxes').checked,opening:$('minute-references').checked},j=>{
        for(const line of $('study-chart').querySelectorAll('[data-minute-cursor]')){
          line.setAttribute('visibility',j<0?'hidden':'visible');
          if(j>=0){line.setAttribute('x1',x(visible[j]));line.setAttribute('x2',x(visible[j]))}
        }
      });
    let svg='<svg data-right="'+R+'" viewBox="0 0 '+W+' '+H+'" role="img" aria-label="'+esc(title)+'">';
    for(const v of Array.from({length:pricePlot?6:3},(_,i)=>low+span*i/(pricePlot?5:2))){
      const tick=fields[0]==='volume'?Intl.NumberFormat('en',{notation:'compact'}).format(v):number(v,fields[0]==='dif'?3:2);
      svg+='<g data-plot-hint="纵轴刻度 · '+tick+'"><line x1="'+L+'" x2="'+(W-R)+'" y1="'+y(v)+'" y2="'+y(v)+'" stroke="var(--grid)"/><text x="'+(W-63)+'" y="'+(y(v)+4)+'">'+tick+'</text></g>';
    }
    svg+='<svg x="'+L+'" width="'+(W-R-L)+'" height="'+H+'" viewBox="'+L+' 0 '+(W-R-L)+' '+H+'" overflow="hidden">';
    for(const s of timeline.sessions){
      const a=Math.max(L,L+(timeSlot(s.start)-start)*dx),b=Math.min(W-R,L+(timeSlot(s.end)-start)*dx);
      if(b<=a)continue;
      if(s.id!=='regular')svg+='<rect class="session-shade '+s.id+'" pointer-events="none" x="'+a+'" y="'+T+'" width="'+(b-a)+'" height="'+(H-B-T)+'"/>';
      if(pricePlot&&b-a>30)svg+='<text class="session-label '+s.id+'" x="'+(a+3)+'" y="15">'+esc(s.label)+'</text>';
    }
    if(pricePlot&&$('minute-references').checked&&visible.length){
      const refs=[['昨收',timeline.previous,timeline.referenceStart||0,'var(--axis)']];
      const opening=timeline.opening;
      if(opening){
        const first=timeSlot(opening.end);
        refs.push(['开盘 15 分钟上沿',opening.high,first,'var(--resist-medium)'],['开盘 15 分钟下沿',opening.low,first,'var(--support-medium)']);
      }
      for(const [name,price,first,c] of refs){
        const left=L+(Math.max(first,start)-start)*dx,right=x(visible.at(-1));
        if(!Number.isFinite(price)||price<low||price>high||right<=left)continue;
        svg+='<line data-plot-hint="'+name+' · '+number(price)+' '+unit+'" x1="'+left+'" x2="'+right+'" y1="'+y(price)+'" y2="'+y(price)+'" stroke="'+c+'" stroke-dasharray="5 5"/>';
      }
    }
    const ref=rows[visible.at(-1)]?.close;
    let nearest=null;
    if(fields[0]==='close'&&daily&&visible.length){
      const index=daily.before(timeline.date);
      for(const n of dailyStudy.enabled){
        const value=daily.mean(index,n);
        if(value==null||value<low||value>high)continue;
        const name=n+' 日均线',color=dailyAverages.colors[n],tip=name+' · '+number(value)+' '+unit+' · 上一交易日收盘';
        svg+='<path data-plot-hint="'+esc(tip)+'" d="M'+x(visible[0])+' '+y(value)+'H'+x(visible.at(-1))+'" stroke="'+color+'" stroke-width="1"/>';
        const atr=daily.atr(index);
        if(atr&&Math.abs(value-ref)<=atr&&(!nearest||Math.abs(value-ref)<Math.abs(nearest.value-ref)))nearest={value,name,color,tip,tolerance:atr*.25};
      }
    }
    const levels=levelOverlay(zones,[],low,high,y,L,W-R,gutter,'data-plot-hint',grades,ref,nearest,
      time=>L+(timeSlot(time)-start)*dx,unit);
    svg+=levels.lines;
    if(pricePlot){
      svg+=indexReference.show('minute',true,!!minuteIndex(),visible.map(i=>rows[i]),j=>x(visible[j]),y,low,high,dx,'data-plot-hint');
      let last=null,path='';
      for(const i of visible){
        const r=rows[i].vwapReference;
        if(!r){last=null;continue}
        path+=(last===r?'L':'M')+x(i)+' '+y(r.value)+' ';
        last=r;
      }
      if(path)svg+='<path data-plot-hint="上一常规盘收盘 VWAP · 固定参考" d="'+path+'" fill="none" stroke="var(--yellow)" stroke-width="1.5" stroke-dasharray="5 4"/>';
    }
    for(const box of boxes){
      const x1=x(indices.get(box.start)),x2=x(indices.get(box.end)),confirm=x(indices.get(box.formed));
      const when=new Date(Date.parse(box.formed)+60000).toLocaleTimeString('en-GB',{timeZone:'America/New_York',hour:'2-digit',minute:'2-digit'});
      const label='平台于 '+when+' ET 首次确认 · '+number(box.bottom)+'–'+number(box.top)+' · 上沿 '+box.highs+' 次 / 下沿 '+box.lows+' 次';
      svg+='<g data-plot-hint="'+esc(label)+'"><rect x="'+x1+'" y="'+y(box.top)+'" width="'+(x2-x1)+'" height="'+(y(box.bottom)-y(box.top))+'" fill="var(--purple)" fill-opacity=".13" stroke="var(--purple)" stroke-opacity=".6"/><path d="M'+confirm+' '+y(box.top)+'V'+y(box.bottom)+'" stroke="var(--purple)" stroke-dasharray="2 2"/></g>';
    }
    if(rsiPlot){
      for(const [level,label,color] of [[Number(oversold.value),'超卖','--blue'],[70,'超买','--yellow']]){
        svg+='<g data-plot-hint="'+label+'观察线 '+level+'"><line x1="'+L+'" x2="'+(W-R)+'" y1="'+y(level)+'" y2="'+y(level)+'" stroke="var('+color+')" stroke-dasharray="4 4"/><text x="'+(W-R-4)+'" y="'+(y(level)-2)+'" text-anchor="end">'+level+'</text></g>';
      }
    }
    fields.forEach((k,j)=>{
      if(k==='hist'||k==='volume'){
        for(const i of visible){
          const b=rows[i];
          if(!Number.isFinite(b[k]))continue;
          const size=intradayView.span(b)*dx;
          svg+='<rect data-plot-hint="'+fieldMeaning[k].replace('美元',unit)+'" x="'+(x(i)+dx/2-size*.85)+'" y="'+Math.min(y(0),y(b[k]))+'" width="'+Math.max(.7,size*.7)+'" height="'+Math.max(.6,Math.abs(y(0)-y(b[k])))+'" fill="'+(k==='volume'?colors[2]:b[k]>=0?colors[0]:'var(--down)')+'" opacity=".65"/>';
        }
        return;
      }
      let path='',prev=-1;
      visible.forEach(i=>{
        const b=rows[i];if(b.quoteTime||!Number.isFinite(b[k]))return;
        const prior=rows[prev];
        const joined=prior&&(k!=='vwap'||prior.session===b.session)&&Date.parse(b.time)-Date.parse(prior.time)===intradayView.span(prior)*60000;
        path+=(joined?'L':'M')+x(i)+' '+y(b[k])+' ';prev=i;
        if(k==='close'&&!joined)svg+='<circle cx="'+x(i)+'" cy="'+y(b[k])+'" r="2" fill="'+colors[j]+'"/>';
      });
      svg+='<g data-plot-hint="'+fieldMeaning[k].replace('美元',unit)+'"><path d="'+path+'" stroke="'+colors[j]+'" stroke-width="1.8" fill="none"/><path d="'+path+'" stroke="transparent" stroke-width="8" fill="none"/></g>';
      const i=rows.length-1,live=rows[i];
      if(code&&k==='close'){
        const n=visible.findLast(n=>!rows[n].quoteTime&&rows[n].complete!==false&&Number.isFinite(rows[n].close));
        if(n!==undefined)svg+='<circle data-confirmed-minute data-plot-hint="已收盘 · '+barClock(rows[n])+' ET · '+number(rows[n].close)+' 点" cx="'+x(n)+'" cy="'+y(rows[n].close)+'" r="3" fill="'+colors[j]+'"/>';
      }
      if(k==='close'&&live.quoteTime&&visible.includes(i)){
        const last=rows[i-1];
        if(last&&(last.session||'regular')==='regular'&&axis[i]===axis[i-1]+1)svg+='<line x1="'+x(i-1)+'" y1="'+y(last.close)+'" x2="'+x(i)+'" y2="'+y(live.close)+'" stroke="'+(code?'var(--accent)':colors[j])+'" stroke-dasharray="3 3"/>';
        const style=code?'r="4.5" fill="var(--surface)" stroke="var(--accent)" stroke-width="2"':'r="4" fill="'+colors[j]+'"';
        const hint=code?selected+' 报价估算 · '+barClock(live)+' ET · '+number(live.close)+' 点 · 本分钟未收盘':'实时暂价 · 本分钟未收盘';
        svg+='<circle data-live-minute="'+esc(live.quoteTime)+'" data-plot-hint="'+esc(hint)+'" cx="'+x(i)+'" cy="'+y(live.close)+'" '+style+'/>';
      }
    });
    if(oscillator){
      let lastEvent='';
      for(const i of visible){
        const b=rows[i];
        for(const event of b.divergences||[]){
          if(event.key!==fields[0])continue;
          const top=event.label==='顶背离',cx=x(i),cy=y(b[event.key]),dir=top?-1:1;
          lastEvent=b.time.slice(5,10)+' '+barClock(b)+' ET '+event.label;
          const hint=esc(lastEvent+'收盘确认 · 拐点 '+etClock(event.first)+' → '+etClock(event.second)
            +' ET · 价格 '+event.prices.map(v=>number(v)).join(' → ')+' · '+(rsiPlot?'RSI('+rsiPeriod.value+')':'DIF')+' '+event.values.map(v=>number(v,3)+(rsiPlot?'（'+rsiZone(v)+'）':'')).join(' → '));
          svg+='<path data-divergence="'+event.key+'" data-plot-hint="'+hint+'" tabindex="0" aria-label="'+hint+'" d="M'+cx+' '+cy+'l-5 '+(dir*7)+'h10Z" fill="var(--'+(top?'down':'up')+')" stroke="var(--chart-label)" stroke-width="1"><title>'+hint+'</title></path>';
        }
      }
      const hasValues=visible.some(i=>Number.isFinite(rows[i][fields[0]]));
      const lastValue=rows[visible.at(-1)]?.[fields[0]];
      if(rsiPlot&&Number.isFinite(lastValue))title+=' · '+number(lastValue,2)+' '+rsiZone(lastValue);
      title+=' · '+(lastEvent?'最近确认 '+lastEvent:hasValues?'可见区间无已确认背离':'可见区间暂无已预热的收盘指标');
    }
    for(const [name,t1,v1,t2,v2,level] of lines){
      if(!indices.has(t1)||!indices.has(t2))continue;
      const col=name.startsWith('通道')?colors[2]:name.startsWith('平台')?colors[3]:name.startsWith('支撑')?colors[0]:colors[1];
      const hint=name+' · 最新窗口拟合或测算 · 起点 '+number(v1)+' / 终点 '+number(v2)+levelHint(level);
      const path='M'+x(indices.get(t1))+' '+y(v1)+'L'+x(indices.get(t2))+' '+y(v2);
      svg+='<g data-plot-hint="'+esc(hint)+'"><path fill="none" stroke="'+col+'" stroke-width="'+levelStyle(level).width+'" stroke-dasharray="'+levelStyle(level).dash+'"  d="'+path+'"/><path fill="none" stroke="transparent" stroke-width="9" d="'+path+'"/></g>';
    }
    const markColors={formed:'var(--purple)',first:'var(--yellow)',confirmed:'var(--up)',returned:'var(--down)'};
    for(const event of events){
      const label=esc(event.at.slice(11,16)+' ET · '+event.status);
      svg+='<circle data-plot-event="'+esc(event.id)+'" tabindex="0" aria-label="'+label+'" cx="'+x(indices.get(event.time))+'" cy="'+y(event.price)+'" r="4" fill="'+markColors[event.stage]+'" stroke="var(--chart-label)"><title>'+label+'</title></circle>';
    }
    const ticks=Math.max(2,Math.min(8,Math.floor((W-L-R)/105)));
    for(const i of new Set(Array.from({length:ticks},(_,j)=>visible[Math.round((visible.length-1)*j/(ticks-1))]).filter(Number.isInteger))){
      const dt=rows[i].time;
      const label=minute?barClock(rows[i]):dt.slice(5,10);
      svg+='<text data-plot-hint="时间刻度 · '+esc(label)+' ET" x="'+x(i)+'" y="'+(H-2)+'" text-anchor="'+(i===visible[0]?'start':i===visible.at(-1)?'end':'middle')+'">'+esc(label)+'</text>';
    }
    svg+='</svg>'+levels.labels;
    svg+='<line data-minute-cursor visibility="hidden" pointer-events="none" y1="'+T+'" y2="'+(H-B)+'" stroke="var(--axis)" stroke-dasharray="3 3"/>';
    if(pricePlot&&visible.length){
      const i=visible.at(-1),price=rows[i].close,yy=y(price);
      svg+='<g data-plot-hint="'+(i===rows.length-1?'末笔可见价格':'视窗末价')+' · '+number(price)+' '+unit+'"><line x1="'+x(i)+'" x2="'+(W-R)+'" y1="'+yy+'" y2="'+yy+'" stroke="var(--up)" stroke-dasharray="3 3"/><rect x="'+(W-68)+'" y="'+(yy-11)+'" width="66" height="22" rx="4" fill="var(--text)"/><text x="'+(W-35)+'" y="'+(yy+4)+'" text-anchor="middle" style="fill:var(--surface);font:bold 13px sans-serif">'+number(price)+'</text></g>';
    }
    if(fields[0]==='close')svg+=priceGuide(L,W-R,T,H-B,low,high,67,W-68);
    const keys=legend.map(([name,color])=>'<span class="minute-key" style="--key-color:var(--'+color+')">'+esc(name)+'</span>').join('');
    return '<figure data-units="'+units+'" data-fields="'+fields.join(',')+'"><figcaption>'+esc(title)+(keys?'<span class="minute-keys">'+keys+'</span>':'')+'</figcaption>'+svg+'</svg><output class="chart-tip" hidden></output></figure>';
  }
  function drawMinutes(){
    const quote=liveMinute(), closed=data?.minutes||[];
    const clock=quotePacket||state?.market;
    const tradingDay=clock?.open?clock.et?.slice(0,10):null;
    const sameDay=!tradingDay||!closed.length||closed.at(-1).time.slice(0,10)===tradingDay;
    const history=sameDay?closed:[];
    const live=quote&&(!history.length||Date.parse(quote.time)>Date.parse(history.at(-1).time))?quote:null;
    const view=window.chartSessions?.();
    const priorDate=timeline.date;
    const code=minuteIndex(),idx=code&&state?.index_chart?.code===code?state.index_chart:null;
    const factor=t=>chartRatio(idx?.factors,t),project=rows=>code?intradayView.pointRows(rows,factor):rows;
    const regular=live?[...history,live]:history;
    timeline=intradayView.compose(project(regular),view&&code?{...view,bars:project(view.bars)}:view);
    const packet=view?.data;
    timeline.zones=packet&&packet.trade_date!==packet.latest_trade_date?packet.cross_levels:
      data?.symbol===selected?data.cross_levels:[];
    if(timeline.date!==priorDate)renderSessionVolume();
    const rows=timeline.rows;
    indexComparison.layout('minute',!code&&mode==='live'&&rows.length);
    const dayFactor=rows.find(b=>(b.session||'regular')==='regular'&&b.time.startsWith(timeline.date))?.time;
    const k=code?factor(dayFactor):1;
    projectedMomentum=packet?view.bars.filter(b=>b.complete!==false).map(b=>({...b,interval:5})):
      rows.filter(b=>!b.quoteTime&&b.complete!==false);
    const periodLabel=packet?'全时段 5 分钟':'常规盘 1 分钟';
    $('minute-subplots').disabled=!rows.length;
    $('minute-subplots').parentElement.title=periodLabel+' · 顶背离用红色向下三角，底背离用绿色向上三角。标在确认收盘处，可悬停查看两个拐点。';
    projectedMinutes=rows;
    let overlay=sameDay&&timeline.native&&(!code||k)?data?.intraday_overlay:null;
    if(code&&overlay)overlay={
      lines:overlay.lines.map(([name,t1,v1,t2,v2,...rest])=>[name,t1,v1*k,t2,v2*k,...rest]),
      boxes:overlay.boxes.map(b=>({...b,top:b.top*k,bottom:b.bottom*k})),
      events:overlay.events.map(e=>({...e,price:e.price*k}))
    };
    const lines=$('minute-channel').checked?overlay?.lines||[]:[];
    const boxes=$('minute-boxes').checked?overlay?.boxes||[]:[];
    const events=$('minute-marks').checked?overlay?.events||[]:[];
    const legend=[[code?'指数点数':'价格','up']];if(rows.some(b=>Number.isFinite(b.vwap)))legend.push([code?'常规盘 VWAP（点）':'常规盘 VWAP','yellow']);
    if(rows.some(b=>b.vwapReference))legend.push(['收盘 VWAP 参考（虚线）','yellow']);
    if(lines.length)legend.push(['趋势通道','blue']);
    if(boxes.length)legend.push(['平台','purple']);
    const plottedLive=rows.at(-1)?.quoteTime&&rows.at(-1);
    const caption=packet&&packet.trade_date!==packet.latest_trade_date?'历史交易日':
      plottedLive?(code?'○ '+selected+' 报价估算 ':'实时暂价 ')+number(plottedLive.close)+(code?' 点':'')+' · '+barClock(plottedLive)+' ET · 本分钟未收盘':
      !(quotePacket?quotePacket.connected:stateReachable&&state?.connected)?'行情连接中断 · 显示已收盘分钟':
      clock?.open?(code?'等待 '+selected+' 可用的新报价':'等待最新报价')+' · 显示已收盘分钟':'常规盘已结束';
    const tail=rows.at(-1),daily=dailyStudy.source({symbol:selected});
    const previous=daily&&timeline.date?daily.rows[daily.before(timeline.date)]:null;
    const previousAnchor=code&&previous&&indexReference.at(idx?.factors,previous[0]+'T23:59:59Z');
    const prevK=code?(previousAnchor?.[1]||null):1;
    const prev=previous&&prevK?previous[3]*prevK:null;
    const rth=rows.filter(b=>b.time.slice(0,10)===timeline.date&&(b.session||'regular')==='regular'&&!b.quoteTime&&b.complete!==false);
    const opening=intradayView.openingRange(rth),vwap=rth.at(-1)?.vwap;
    timeline.previous=prev;timeline.opening=opening;
    timeline.referenceStart=view?.data?.previous_chart?timeSlot(view.data.sessions[0].start):0;
    const preSource=tail&&tail.session!=='overnight'&&view?.data?.sessions.find(s=>s.id==='pre');
    const preK=code?factor(preSource?.start):1;
    const pre=preSource&&preK?{...preSource,low:preSource.low*preK,high:preSource.high*preK}:null;
    const lastText=tail?(tail.quoteTime||tail.complete===false?'暂价':'收盘价'):'';
    const head=tail?'<div class="minute-readout"><div><small>'+esc(code||selected)+(code?' · '+indexLabels[selected][0]+' · ETF 估算（点）':'')+' · '+tail.time.slice(0,10)+' · '+intradayView.labels[tail.session||'regular']+' '+barClock(tail)+' ET</small><strong>'+number(tail.close)+(code?' 点':'')+'</strong><span>'+lastText+(prev?'　较昨收 '+pct(100*(tail.close/prev-1)):'')+'</span></div><div><small>昨收</small><b>'+number(prev)+'</b></div>'+
      (tail.vwapReference?'<div><small>'+esc(tail.vwapReference.date)+' 收盘 VWAP'+(tail.vwapReference.estimated?'（5 分钟估算）':'')+'</small><b>'+number(tail.vwapReference.value)+'</b></div>':
        Number.isFinite(vwap)?'<div><small>常规盘 VWAP'+(rth.at(-1).vwapEstimated?'（含 5 分钟估算）':'')+'</small><b>'+number(vwap)+'</b></div>':'')+
      (opening?'<div><small>开盘 15 分钟低 / 高</small><b>'+number(opening.low)+' / '+number(opening.high)+'</b></div>':'')+
      (pre?.count?'<div><small>盘前低 / 高</small><b>'+number(pre.low)+' / '+number(pre.high)+'</b></div>':'')+'</div>':'';
    const message=view?'扩展时段 5 分钟 · '+(rows.some(b=>!b.session&&!b.quoteTime)?'常规盘保留 1 分钟':'常规盘按 5 分钟估算')+' · 美东时间'+(packet?.levels_as_of?' · 关键位截至 '+packet.levels_as_of.slice(0,10)+' 收盘':'')+(code?' · '+caption:''):caption;
    $('study-chart').innerHTML=head+plot(rows,['close','vwap'],{title:message,legend,minute:true,lines,boxes,events})
      +plot(rows,['volume'],{range:[0,Math.max(1,...rows.map(b=>b.volume||0))],title:(code?selected+' ETF · ':'')+(view?'成交量 · 每根实际股数（见悬停周期）':'分钟成交量 · 股'),minute:true})
      +plot(projectedMomentum,['dif','dea','hist'],{title:(code?selected+' ETF（美元） · ':'')+periodLabel+' MACD (12,26,9) · 绿线 DIF / 金线 DEA / 柱为差值',minute:true})
      +plot(projectedMomentum,[rsiKey()],{range:[0,100],title:(code?selected+' ETF · ':'')+periodLabel+' RSI('+rsiPeriod.value+') · 超卖 < '+oversold.value+' / 超买 > 70',minute:true});
    if(!rows.length){
      indexReference.show('minute',true,!!code,[]);
      indexReference.structural('minute',code,null);
      $('study-chart').textContent=code?'等待该时段的 ETF 分钟行情和同期指数换算基准':view?(view.data?.error||$('extended-status').textContent||'等待所选时段行情'):caption;
    }
    restoreMinuteHover();
  }
  function restoreMinuteHover(){
    if(minutePointer){
      const {x,y}=minutePointer;
      const target=document.elementFromPoint(x,y);
      if(target&&charts.contains(target)){
        moveMinuteGuide();
        if(!pan)showHint(target,x,y);
      }
    }
  }
  // Keep open disclosures, selected text and the browser's scroll anchor on unchanged research.
  const studyMarkup=new WeakMap();
  function setStudyHTML(id,html){
    const node=$(id);
    if(studyMarkup.get(node)===html)return;
    node.innerHTML=html;
    studyMarkup.set(node,html);
  }
  function minutePause(){
    if(refreshError||!stateReachable||!state?.connected||quotePacket?.connected===false)
      return '行情连接中断，暂停最新分钟评分。';
    const stamp=data?.minute_score?.as_of,market=state.market;
    if(!stamp||!data.expected_minute)return '等待已收盘分钟评分。';
    // Use the same three-second settlement window as the minute-bar feed.
    const now=Math.max(Date.parse(state.now),Date.parse(quotePacket?.et)||0);
    const close=Date.parse(market.close),boundary=Math.floor((now-3000)/60000)*60000;
    let expected=Date.parse(data.expected_minute);
    if(market.open||market.close_confirmation||(Number.isFinite(close)&&now>=close))
      expected=Math.max(expected,Math.min(boundary,close));
    if(!(Date.parse(stamp)>=expected))return '分钟行情滞后，暂停最新分钟评分。';
    return '';
  }
  function render(){
    minuteMA();
    if(section!=='intraday'){
      $('minute-index-band').hidden=true;
      $('minute-index-benchmark').hidden=true;
    }
    const minute=section==='intraday', rows=minute?data?.minutes:data?.candles;
    const sessionView=window.chartSessions?.(),extK=section==='structure'&&!!intradayView.periods[period]&&!!sessionView?.data;
    const showNative=intradayView.includesRegular(sessionView,rows?.at(-1)?.time.slice(0,10));
    const sessionKey=(minute||extK)&&sessionView?[sessionView.day,sessionView.data?.trade_date,sessionView.filter].join('/'):'';
    if(aiSession!==sessionKey){aiSession=sessionKey;resetAI()}
    lastMinutePause=minute?minutePause():'';
    const latest=minute&&rows?.length&&data.minute_score&&!lastMinutePause?{...data.minute_score,at:rows.at(-1).time,cutoff:data.minute_score.as_of}:null;
    pointScores.sync('study',selected,minute?'1m':period,mode==='live'&&!minuteIndex()&&(minute||!refreshError)&&['structure','intraday'].includes(section)&&!!rows?.length&&(!minute||showNative),
      latest,lastMinutePause);
    const expanded=$('study-inactive')?.open;
    $('study-heading').textContent=(minuteIndex()?minuteIndex()+' · '+indexLabels[selected][0]:selected)+(minute?' · 分时走势':' · 个股研究');
    if($('studies').dataset.section!==section){
      if($('studies').dataset.section==='intraday')minuteOptionsOpen=$('study-options').open;
      $('study-options').open=!minute||minuteOptionsOpen;
      $('studies').dataset.section=section;
    }
    $('study-options').hidden=mode!=='live'||!['intraday','structure'].includes(section);
    $('study-journal-link').hidden=section==='fundamental'||mode!=='live';
    $('study-tf-label').hidden=section!=='structure';
    for(const b of $('study-periods').children){b.classList.toggle('active',b.dataset.period===period);b.setAttribute('aria-pressed',String(b.dataset.period===period))}
    $('plot-tools').hidden=!(mode==='live' && (section==='structure'?extK||data?.candles?.length:minute&&(sessionView||data?.minutes?.length)));
    $('study-price').hidden=section!=='structure'||mode!=='live'||(!extK&&!data?.candles?.length);
    if(!minute||mode!=='live'||!data)$('study-chart').replaceChildren();
    const historicalExt=extK&&sessionView.data.trade_date!==data?.candles?.at(-1)?.time.slice(0,10);
    if(mode!=='live'||!data||historicalExt||minute&&!showNative){
      setStudyHTML('study-cards','');setStudyHTML('study-section-action','');
    }
    if(!minute||!showNative||!data?.intraday_overlay?.events?.length)setStudyHTML('minute-events','');
    $('study-layers').hidden=mode!=='live'||!['structure','intraday'].includes(section);
    $('study-strengths').hidden=$('study-layers').hidden;
    $('study-strengths').querySelector('[data-kind="local"]').hidden=section!=='structure';
    for(const input of $('study-layers').querySelectorAll('input'))
      input.parentElement.hidden=input.id==='study-cross'?false:input.id==='technical-lines'?section!=='structure':section!=='intraday';
    indexReference.controls('minute',minuteIndex());
    indexComparison.controls('minute',!activeIndex()&&(minute||section==='structure'));
    if(!minute||!data&&!sessionView)indexComparison.layout('minute',false);
    aiReading.show('study-answer',aiView);
    if(mode!=='live'){ $('study-status').textContent='切换到实时工作台可查看真实数据研究。';return; }
    if(!data){$('study-status').textContent=refreshError||'等待常规盘研究数据';if(minute&&sessionView)drawMinutes();if(extK)priceChart.draw();return;}
    const items=data.sections[section], stamp=data.times[section];
    const labels={structure:'形态和指标截至已收盘 K 线',intraday:'常规时段 · 1 分钟',fundamental:'moomoo 估值快照',longterm:'日线收盘观察'};
    let status=(minuteIndex()?'图中价格和 VWAP 为估算点数 · '+selected+' 提供成交量与下方 ETF 指标 · ':'')+labels[section]+(stamp?' · '+stamp.slice(0,16).replace('T',' ')+' ET':' · 暂无数据');
    if(section==='intraday' && stamp){
      if(data.current_clock)status+=' · 查询时市场为'+data.current_clock+'（'+(data.current_clock==='常规盘'?'盘中':'非盘中')+'）';
      status+=' · '+(lastMinutePause||'最近已完成分钟');
      if(data.minute_gaps)status+=' · 缺失 '+data.minute_gaps+' 根分钟线，指标可能失真';
    }
    if(section==='longterm' && stamp && stamp<data.expected_daily)status+=' · 日线滞后';
    if(data.errors[section])status+=' · '+data.errors[section];
    if(section==='structure')status+=periodNote(data.tf)+' · 图中「暂价」随行情更新，悬停显示所指 K 线';
    $('study-status').textContent=refreshError?refreshError+' · 显示上次研究结果 · '+status:status;
    if(section==='structure'){
      priceChart.draw();
      if(extK)$('study-status').textContent=status+' · 扩展时段按底色区分，研究指标使用常规盘';
      if(historicalExt){$('study-status').textContent=sessionView.data.trade_date+' · 历史时段行情';return}
    }else if(section==='intraday'){
      const overlay=data.intraday_overlay||{lines:[],boxes:[],events:[]};
      drawMinutes();
      if(sessionView&&!showNative){$('study-status').textContent='所选交易日与时段 · 5 分钟行情';return}
      if(overlay.events.length){
        const latest=overlay.events.at(-1);
        const events=overlay.events.slice().reverse().map(e=>'<li>'+esc(e.at.slice(11,16)+' ET · '+e.status+' · '+number(e.price))+
          metricButton(e.id,'AI 解读')+'</li>').join('');
        setStudyHTML('minute-events','<details><summary>'+esc((minuteIndex()?selected+' ETF · ':'')+'最近提醒 '+latest.at.slice(11,16)+' ET · '+latest.status+'（当日 '+overlay.events.length+' 条）')+'</summary><ol>'+events+'</ol></details>');
      }
    }
    if(!Object.keys(items).length){setStudyHTML('study-cards','');setStudyHTML('study-section-action','');return}
    setStudyHTML('study-section-action',metricButton('all',minute?(minuteIndex()?'AI 解读 '+selected+' 常规盘 ETF 指标 ↗':'AI 解读常规盘 1 分钟指标 ↗'):'AI 解读整个'+sections[section]+' ↗'));
    const card=([id,v])=>
      '<article'+(v.overlay?' data-shape="'+esc(id)+'"':'')+'><div class="rule-heading"><h4>'+esc(v.title)+'</h4>'+metricButton(id,'AI 解读')+'</div><strong>'+esc(v.status)+'</strong> '+gradeBadge(studyGrade(id,v,data,section))+
      (v.overlay?'<button type="button" class="pattern-toggle" aria-pressed="'+selectedPatterns.has(id)+'">'+(selectedPatterns.has(id)?'隐藏形态':'在图上显示')+'</button>':'')+v.facts.map(f=>'<p>'+esc(f)+'</p>').join('')+(v.url?'<a class="text-button" href="'+esc(v.url)+'" target="_blank" rel="noreferrer">查看 SEC 原始披露 ↗</a>':'')+'</article>';
    const entries=Object.entries(items);
    if(minute){
      const momentum=new Set(['macd','rsi','macd_div','rsi_div']);
      const groups=[['常规盘 1 分钟价格与结构',entries.filter(([id])=>!momentum.has(id))],['常规盘 1 分钟动量与背离',entries.filter(([id])=>momentum.has(id))]];
      setStudyHTML('study-cards',groups.filter(([,rows])=>rows.length).map(([title,rows])=>
        '<section class="minute-card-group"><h3>'+(minuteIndex()?selected+' ETF · ':'')+title+'</h3><div>'+rows.map(card).join('')+'</div></section>').join(''));
      return;
    }
    if(section!=='structure'){setStudyHTML('study-cards',entries.map(card).join(''));return;}
    const patterns=new Set(['top2','bottom2','top3','bottom3','harami','engulf','inside','doji']);
    const indicators=new Set(['ma20','ma50','ma200','volume','atr']);
    const shapes=entries.filter(([id])=>patterns.has(id));
    const inactive=([,v])=>['未出现','未识别'].includes(v.status);
    const blocks=[
      ['通道、平台与关键位',entries.filter(([id])=>!patterns.has(id)&&!indicators.has(id))],
      ['已出现和待确认的形态',shapes.filter(row=>!inactive(row))],
      ['均线、波幅与成交量',entries.filter(([id])=>indicators.has(id))]
    ];
    let html=blocks.filter(([,rows])=>rows.length).map(([heading,rows])=>'<h3 class="study-group">'+heading+'</h3>'+rows.map(card).join('')).join('');
    const other=shapes.filter(inactive);
    if(other.length)html+='<details id="study-inactive"><summary>未触发的形态（'+other.length+'）</summary><div>'+other.map(card).join('')+'</div></details>';
    setStudyHTML('study-cards',html);
    const inactivePanel=$('study-inactive');if(inactivePanel&&expanded)inactivePanel.open=true;
  }
  async function sync(force=false){
    connectMinute();
    const next=context();
    if(key!==next){key=next;selectedPatterns.clear();data=null;refreshError='';priceChart.reset();resetView();generation++;pending=false;last=0;resetAI();render();}
    if(visible&&section==='structure'&&data){
      const tail=liveTail(),signature=JSON.stringify(tail?.bars?.slice(-2));
      if(tailSignature!==signature){tailSignature=signature;priceChart.draw()}
    }
    let refreshAfter=60000;
    if(minutePage()&&section==='intraday'&&data){
      const q=liveMinute(),signature=[minuteIndex(),state?.index_chart?.factors?.at(-1)?.join(','),q?.quoteTime,q?.close,quotePacket?.connected,quotePacket?.open,stateReachable,state?.connected,state?.market?.open,(quotePacket?.et||state?.market?.et)?.slice(0,10)].join('/');
      if(lastMinutePause!==minutePause()){minuteSignature=signature;render()}
      else if(minuteSignature!==signature){minuteSignature=signature;drawMinutes()}
      const boundary=Math.floor((Date.parse(quotePacket?.et||state?.now)-3000)/60000)*60000;
      const expected=quotePacket?.open?boundary:Math.min(boundary,Date.parse(state?.market?.close));
      if((quotePacket?.open||(stateReachable&&(state?.market?.open||state?.market?.close_confirmation)))&&
         (!data.times.intraday||Date.parse(data.times.intraday)<expected))refreshAfter=5000;
    }
    if(mode!=='live'||(!visible&&!minutePage()&&!force)||pending||(!force&&Date.now()-last<refreshAfter))return;
    pending=true;
    const g=generation;
    try{
      const response=await request('/api/studies/'+encodeURIComponent(selected)+'?tf='+period+'&section='+section+(section==='intraday'?'&'+rsiSettings():''),'GET',undefined,45000);
      if(g===generation){if(data?.times[section]!==response.times[section])resetAI();data=response;refreshError='';render();}
    }catch(e){if(g===generation){refreshError='研究更新失败 · '+e.message;if(section!=='structure'&&section!=='intraday')data=null;render();}}
    finally{if(g===generation){last=Date.now();pending=false;}}
  }
  window.openStudySection=name=>{
    if(section!==name){section=name;resetAI();}
    sync();
  };
  window.setStudyPeriod=tf=>{period=tf};
  document.addEventListener('trenddesk-sessions',e=>{
    if((minutePage()&&section==='intraday')||(location.hash==='#studies'&&section==='structure'&&intradayView.periods[period])){
      if(e.detail.reset)resetView();
      render();
    }
  });
  $('study-periods').onclick=e=>{const b=e.target.closest('[data-period]');if(b&&period!==b.dataset.period){period=b.dataset.period;sync(true)}};
  $('study-journal-link').addEventListener('click',()=>{
    $('journal-scope').value='current';
    $('journal-kind').value=section==='longterm'?'timing':'';
    $('journal-tf').value=section==='intraday'?'1m':section==='longterm'?'1D':period;
  });
  $('study-refresh').onclick=()=>sync(true);
  $('minute-actions-toggle').onclick=e=>{const b=e.currentTarget;b.setAttribute('aria-expanded',String(b.getAttribute('aria-expanded')!=='true'))};
  for(const input of $('study-layers').querySelectorAll('input'))bindLayer(input.id,render,!['minute-index-levels','minute-index-compare'].includes(input.id));
  document.addEventListener('index-levels-ready',()=>{
    if(minutePage()&&section==='intraday')drawMinutes();
    else if(section==='structure'&&!$('study-price').hidden)priceChart.draw();
  });
  bindLayer('minute-subplots',render);
  for(const input of [rsiPeriod,oversold])input.onchange=()=>{
    localStorage.setItem('td-'+input.id,input.value);
    generation++;pending=false;last=0;resetAI();data=null;
    render();document.dispatchEvent(new Event('trenddesk-rsi'));sync(true);
  };
  const plotWidth=svg=>svg.viewBox.baseVal.width-Number(svg.dataset.right)-10;
  function showHint(element,clientX,clientY){
    const figure=element.closest('figure');
    if(!figure||(!data&&section!=='intraday'))return;
    const svg=figure.querySelector('svg'), tip=figure.querySelector('output');
    const target=element.closest('[data-plot-event]');
    const event=target&&data.intraday_overlay?.events.find(v=>v.id===target.dataset.plotEvent);
    const rect=figure.getBoundingClientRect();
    const coords=new DOMPoint(clientX,clientY).matrixTransform(svg.getScreenCTM().inverse());
    const oscillator=['dif,dea,hist','rsi','rsi6'].includes(figure.dataset.fields);
    const rows=section==='intraday'?(oscillator?projectedMomentum:projectedMinutes):data.candles;
    if(!rows.length)return;
    const count=Number(figure.dataset.units);
    const slot=Math.floor((coords.x-10)*viewport(count).count/plotWidth(svg))+viewport(count).start;
    const row=section==='intraday'?minuteAt(slot,rows):rows[slot];
    const hint=element.closest('[data-plot-hint]')?.dataset.plotHint;
    if(!row&&!event&&!hint&&(coords.x<10||coords.x>10+plotWidth(svg))){tip.hidden=true;return;}
    if(element.closest('.cross-label,[data-index-reference]'))tip.textContent=hint;
    else if(event)tip.textContent=minuteIndex()?event.status+' · '+number(row?.close)+' 点（分钟收盘）':event.status+'\n'+event.facts.join('\n');
    else if(row?.quoteTime)tip.textContent=row.quoteTime.slice(11,19)+' ET · 暂价 '+number(row.close)+(minuteIndex()?' 点':'')+' · 本分钟未收盘';
    else if(!row)tip.textContent=hint||(slot>=count?'未来区域 · 尚无行情数据':'此时段缺少行情');
    else{
      const names={close:'收',vwap:'VWAP',volume:'量',dif:'DIF',dea:'DEA',hist:'柱',rsi:'RSI(14)',rsi6:'RSI(6)',open:'开',high:'高',low:'低'};
      const fields=figure.dataset.fields?figure.dataset.fields.split(','):['open','high','low','close'];
      const time=section==='intraday'?intradayView.labels[row.session||'regular']+' · '+row.time.slice(5,10)+' '+barClock(row)+' ET · '+intradayView.span(row)+' 分钟'+(row.complete===false?'形成中':'收盘'):row.time.slice(0,16).replace('T',' ')+' ET';
      const shown=fields[0]==='close'?['close','high','low','vwap','volume']:fields;
      const ratio=Number.isFinite(row.volume_ratio20)?'本分钟量 / 前 20 根均量　'+number(row.volume_ratio20)+' 倍':'';
      const reference=fields[0]==='close'&&row.vwapReference;
      const warming=oscillator&&fields.some(k=>!Number.isFinite(row[k]))?'此处有行情，连续收盘数据仍在预热：'+fields.filter(k=>!Number.isFinite(row[k])).map(k=>names[k]).join(' / '):'';
      tip.textContent=[time,shown.filter(k=>Number.isFinite(row[k])).map(k=>names[k]+' '+number(row[k],k==='volume'?0:['dif','dea','hist'].includes(k)?3:2)+(minuteIndex()&&['close','low','high','vwap'].includes(k)?' 点':'')).join(' · '),warming,reference?reference.date+' 收盘 VWAP '+number(reference.value)+(minuteIndex()?' 点':''):'',fields[0]==='close'?ratio:'',hint].filter(Boolean).join('\n');
    }
    tip.hidden=false;
    tip.style.left=Math.max(0,Math.min(clientX-rect.left+9,rect.width-tip.offsetWidth))+'px';
    tip.style.top=Math.max(0,clientY-rect.top-tip.offsetHeight-7)+'px';
  }
  const charts=$('study-chart');
  function moveMinuteGuide(){
    const svg=charts.querySelector('figure[data-fields="close,vwap"] > svg');
    if(!svg)return;
    const matrix=svg.getScreenCTM();
    if(!matrix)return;
    const point=new DOMPoint(minutePointer.x,minutePointer.y).matrixTransform(matrix.inverse());
    positionPriceGuide(svg,point.x,point.y);
    const onFigure=document.elementFromPoint(minutePointer.x,minutePointer.y)?.closest('#study-chart figure svg');
    const view=viewport(Number(svg.closest('figure').dataset.units));
    const slot=view.start+Math.floor((point.x-10)*view.count/plotWidth(svg));
    indexComparison.hover('minute',onFigure?minuteAt(slot)?.time:null);
    for(const line of charts.querySelectorAll('[data-minute-cursor]')){
      line.setAttribute('visibility',onFigure&&point.x>=10&&point.x<=10+plotWidth(svg)?'visible':'hidden');
      line.setAttribute('x1',point.x);line.setAttribute('x2',point.x);
    }
  }
  charts.addEventListener('pointerleave',()=>{
    minutePointer=null;
    indexComparison.hover('minute',null);
    clearTips();
    for(const line of charts.querySelectorAll('[data-minute-cursor]'))line.setAttribute('visibility','hidden');
    charts.querySelector('[data-price-guide]')?.setAttribute('visibility','hidden');
  });
  let plotWidthSeen=0;
  new ResizeObserver(([entry])=>{
    const width=entry.contentRect.width;
    if(width===plotWidthSeen)return;
    plotWidthSeen=width;
    if(width&&section==='intraday'&&data)render();
  }).observe(charts);
  charts.addEventListener('focusin',e=>{
    const r=e.target.getBoundingClientRect();
    showHint(e.target,r.left+r.width/2,r.top+r.height/2);
  });
  charts.addEventListener('pointerdown',e=>{
    const figure=e.target.closest('figure');
    if(!figure||e.button!==0||!e.target.closest('svg'))return;
    const svg=figure.querySelector('svg'),units=Number(figure.dataset.units);
    const view=viewport(units);pan={x:e.clientX,y:e.clientY,at:pointAt(e),moved:false,start:view.start,units,count:view.count,step:svg.getScreenCTM().a*plotWidth(svg)/view.count};
    charts.setPointerCapture(e.pointerId);showHint(e.target,e.clientX,e.clientY);
  });
  charts.addEventListener('pointermove',e=>{
    minutePointer={x:e.clientX,y:e.clientY};
    moveMinuteGuide();
    if(!pan){showHint(e.target,e.clientX,e.clientY);return}
    if(Math.hypot(pan.x-e.clientX,pan.y-e.clientY)>=5)pan.moved=true;
    const next=Math.max(0,Math.min(pan.units-Math.max(1,Math.ceil(pan.count*.2)),pan.start+Math.round((pan.x-e.clientX)/pan.step)));
    if(next!==firstSlot){firstSlot=next;render()}
  });
  function minuteAt(slot,rows=projectedMinutes){
    return rows.find(b=>slot>=timeSlot(b.time)&&slot<=barSlot(b));
  }
  function pointAt(e){
    const figure=e.target.closest('figure');if(!figure||!data||!e.target.closest('svg'))return null;
    const svg=figure.querySelector('svg'),p=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse());
    if(p.x<10||p.x>=10+plotWidth(svg))return null;
    const view=viewport(Number(figure.dataset.units)),slot=view.start+Math.floor((p.x-10)*view.count/plotWidth(svg));
    if(section==='structure')return data.candles[slot]?.time;
    if(['dif,dea,hist','rsi','rsi6'].includes(figure.dataset.fields)&&window.chartSessions?.()?.data)return null;
    const row=minuteAt(slot);
    return row&&!row.session&&!row.quoteTime?row.time:null;
  }
  function pick(time){
    if(time)pointScores.pick('study',time);else toast('请选择常规盘已收盘的 1 分钟线评分');
  }
  charts.addEventListener('contextmenu',e=>{if(!minuteIndex()&&e.target.closest('svg')){e.preventDefault();pick(pointAt(e))}});
  charts.addEventListener('pointerup',e=>{
    if(pan&&!pan.moved&&Math.hypot(pan.x-e.clientX,pan.y-e.clientY)<5&&pointScores.enabled('study'))pick(pan.at);
  });
  charts.addEventListener('lostpointercapture',e=>{
    pan=null;
    if(e.pointerType==='mouse')restoreMinuteHover();
  });
  charts.addEventListener('dblclick',()=>{resetView();render()});
  charts.addEventListener('wheel',e=>{
    const f=e.target.closest('figure');if(!f)return;e.preventDefault();
    const svg=f.querySelector('svg'),point=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse());
    zoom(Number(f.dataset.units),e.deltaY<0?.8:1.25,(point.x-10)/plotWidth(svg));
  },{passive:false});
  $('plot-tools').onclick=e=>{
    const action=e.target.closest('[data-zoom]')?.dataset.zoom,f=charts.querySelector('figure');
    if(section==='structure'&&action){if(action==='reset')priceChart.reset();else priceChart.zoom(action==='in'?-10:10);return}
    if(!action||!f)return;
    if(action==='reset'){resetView();render()}else zoom(Number(f.dataset.units),action==='in'?.8:1.25);
  };
  function clearTips(){for(const tip of charts.querySelectorAll('output'))tip.hidden=true;}
  function leaveFigure(e){
    const figure=e.target.closest('figure');
    if(figure&&figure!==e.relatedTarget?.closest?.('figure'))figure.querySelector('output').hidden=true;
  }
  charts.addEventListener('pointerout',leaveFigure);
  charts.addEventListener('focusout',leaveFigure);
  $('study-cards').addEventListener('click',e=>{
    const row=e.target.closest('[data-shape]');
    if(!row||e.target.closest('[data-study-ai],a'))return;
    const id=row.dataset.shape,button=row.querySelector('.pattern-toggle'),shape=data?.sections.structure?.[id];
    if(!shape?.overlay)return;
    if(selectedPatterns.has(id))selectedPatterns.delete(id);
    else{selectedPatterns.add(id);priceChart.reveal(shape.overlay)}
    button.setAttribute('aria-pressed',String(selectedPatterns.has(id)));
    button.textContent=selectedPatterns.has(id)?'隐藏形态':'在图上显示';
    priceChart.draw();
  });
  $('studies').addEventListener('click',async e=>{
    const button=e.target.closest('[data-study-ai]');
    if(!button||aiBusy||refreshError||!data||key!==context())return;
    const id=button.dataset.studyAi, n=++aiSeq;
    const event=data.intraday_overlay?.events.find(v=>v.id===id);
    const label=id==='all'?sections[section]:event?event.at.slice(11,16)+' ET · '+event.status:data.sections[section][id].title;
    const query=new URLSearchParams({section,focus:id,tf:data.tf,profile:$('study-profile').value,as_of:data.times[section]||''});
    if(section==='intraday')for(const [k,v] of rsiSettings())query.set(k,v);
    const title=selected+' · '+label, timeframe=section==='intraday'?'常规盘 · 1 分钟':section==='structure'?$('study-periods').querySelector('[aria-pressed="true"]')?.textContent:'';
    aiBusy=true;aiView={title,pending:'正在解读…'};render();
    $('study-answer').scrollIntoView({block:'nearest'});
    try{
      const a=await request('/api/studies/'+encodeURIComponent(data.symbol)+'/analysis?'+query,'POST',undefined,210000);
      document.dispatchEvent(new Event('trenddesk-ai-usage'));
      if(n===aiSeq)aiView={title,context:[timeframe,aiReading.stamp(a.as_of)].filter(Boolean).join(' · '),answer:a};
    }catch(err){if(n===aiSeq)aiView={title,error:err.message};}
    finally{if(n===aiSeq){aiBusy=false;render();}}
  });
  new IntersectionObserver(entries=>{visible=entries[0].isIntersecting;if(visible)sync();}).observe($('studies'));
  window.syncStudies=()=>sync();
  window.addEventListener('hashchange',()=>connectMinute());
  window.addEventListener('pagehide',()=>{quoteRequest?.abort();quoteSymbol='';quotePacket=null});
  function resume(){if(minutePage()&&!document.hidden){connectMinute(true);sync()}}
  window.addEventListener('pageshow',resume);
  document.addEventListener('visibilitychange',resume);
  window.clearMinuteQuote=()=>{if(section==='intraday'&&data){minuteSignature='';render()}};
})();
