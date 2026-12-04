'use strict';
const indexComparison=(()=>{
  const cache=new Map(),views=new Map(),timers=new Map(),scheduled=new Map();
  let quoteSymbol='',quoteRequest=null,quotePacket=null;
  function followQuote(etf){
    if(etf===quoteSymbol)return;
    quoteRequest?.abort();
    quoteSymbol=etf;quotePacket=null;
    if(etf)quoteRequest=intradayView.watchQuote(etf,packet=>{
      quotePacket=packet;
      views.get('minute')?.update();
    });
  }
  window.addEventListener('pagehide',()=>followQuote(''));
  window.addEventListener('hashchange',()=>{if(location.hash!=='#intraday')followQuote('')});
  const pref=scope=>scope==='study'?'minute':scope;
  function enabled(scope){
    const input=$(pref(scope)+'-index-compare');
    return input.checked&&!input.parentElement.hidden;
  }
  function layout(scope,available){
    const pane=$(scope+'-compare-pane');
    pane.hidden=!(available&&enabled(scope));
    if(pane.hidden){
      if(scope==='minute')followQuote('');
      clearTimeout(timers.get(scope));timers.delete(scope);
      clearTimeout(scheduled.get(scope)?.timer);scheduled.delete(scope);
      views.delete(scope);pane.replaceChildren();return false;
    }
    return true;
  }
  function controls(scope,available){
    const toggle=$(scope+'-index-compare');
    toggle.parentElement.hidden=!available||mode!=='live';
    if(enabled(scope))$(scope+'-index-benchmark').hidden=false;
  }
  document.addEventListener('click',e=>{
    const close=e.target.closest('[data-close-comparison]');
    if(close)$(pref(close.dataset.closeComparison)+'-index-compare').click();
  });
  function read(scope,etf,tf,sessions,tail){
    const params=new URLSearchParams({tf,at:tail.time});
    if(tf==='minute')params.set('span',String(intradayView.span(tail)));
    if(sessions?.data){
      params.set('day',sessions.data.trade_date);
      if(sessions.data.previous_chart)params.set('prior',sessions.data.previous_chart.trade_date);
    }
    const key=etf+'?'+params;
    if(scheduled.get(scope)?.key!==key){
      clearTimeout(scheduled.get(scope)?.timer);scheduled.delete(scope);
    }
    let record=cache.get(key);
    if(!record){
      if(cache.size>=16)cache.delete(cache.keys().next().value);
      record={expires:0};cache.set(key,record);
    }
    if(!record.pending&&!scheduled.has(scope)&&Date.now()>=record.expires){
      const timer=setTimeout(()=>{
        scheduled.delete(scope);
        if(record.pending||Date.now()<record.expires)return;
        record.pending=true;
        request('/api/index-comparison/'+key,'GET',undefined,45000)
          .then(data=>{record.data=data;record.error=''})
          .catch(()=>{record.error='指数行情读取失败'})
          .finally(()=>{record.pending=false;record.expires=Date.now()+30000;document.dispatchEvent(new Event('index-levels-ready'))});
      },120);
      scheduled.set(scope,{key,timer});
    }
    return record;
  }
  function align(data,bars,tf,view){
    const minute=tf==='minute';
    const regular=minute?data.bars:intradayView.candles(data.bars,view?{
      data:view.data,sessions:data.sessions,bars:data.extended,filter:view.filter}:null,tf);
    const native=new Map(regular.map(b=>[Date.parse(b.time),b]));
    const five=new Map([...data.five,...data.extended].map(b=>[Date.parse(b.time),b]));
    const values=bars.map(b=>{
      const t=Date.parse(b.time);
      if(!minute)return native.get(t);
      if(b.quoteTime||b.complete===false)return null;
      const span=intradayView.span(b);
      if(span===1&&native.has(t))return native.get(t);
      // On a minute chart a five-minute close belongs to the last minute only.
      const f=five.get(t+(span-5)*60000);
      return f&&{...f,interval:5};
    });
    if(minute)return {values,curves:[{label:'时段 VWAP',color:'var(--yellow)',scale:true,values:values.map(b=>b?.vwap)}]};
    const indices=new Map(regular.map((b,i)=>[Date.parse(b.time),i]));
    const daily=data.daily?.length?dailyAverages.prepare(data.daily):null;
    const curves=dailyAverages.chartCurves(regular,bars.map(b=>indices.get(Date.parse(b.time))??-1),tf,daily,dailyStudy.enabled,!!view?.data);
    return {values,curves};
  }
  function hover(scope,t){
    const view=views.get(scope);
    if(view?.focus)view.focus(t==null?-1:view.bars.findIndex(b=>b.time===t));
  }
  function quoteSource(etf,data,tf){
    // A completed extended-session bar can be newer than OpenD's regular quote.
    const closes=[[data?.extended?.at(-1),5],[data?.five?.at(-1),5]];
    if(tf==='minute'||tf==='5m')closes.push([data?.bars?.at(-1),tf==='minute'?1:5]);
    const fallback=closes.filter(([b])=>b&&b.complete!==false&&Number.isFinite(b.close))
      .map(([b,n])=>({value:b.close,time:new Date(Date.parse(b.time)+n*60000).toISOString(),
        kind:intradayView.labels[b.session||'regular']+' '+n+' 分钟收盘'}))
      .sort((a,b)=>Date.parse(b.time)-Date.parse(a.time))[0];
    return ()=>{
      const item=state?.items.find(s=>s.symbol===etf);
      let quote=indexReading(item||{symbol:etf});
      const streaming=tf==='minute'&&quoteSymbol===etf;
      const packet=streaming?quotePacket:null;
      const factor=chartRatio(data?.quote_factors,packet?.quote_time);
      if(packet?.connected&&packet.open&&factor&&Number.isFinite(packet.price)){
        quote={value:packet.price*factor,time:packet.quote_time,kind:etf+' 报价估算',provisional:true};
      }
      if(fallback&&(!quote.time||Date.parse(fallback.time)>Date.parse(quote.time)))quote=fallback;
      let kind=quote.kind;
      if(Number.isFinite(quote.value)&&(!stateReachable||!state?.connected))kind='缓存 · '+kind;
      else if(kind==='ETF 估算'&&quote.time===item?.quote_time&&!item.quote_fresh)kind='最近报价估算';
      const market=state?.market,stamp=Date.parse(quote.time),now=Date.parse(packet?.et||state?.now);
      const live=quote.provisional&&stateReachable&&state?.connected&&market?.open&&
        (!streaming||(packet?.connected&&packet.open&&packet.quote_time))&&
        now-stamp>=-5000&&now-stamp<=120000&&stamp<Date.parse(market.close)&&
        stamp>=Date.parse(market.et.slice(0,10)+'T09:30:00'+market.et.slice(-6));
      return {...quote,kind,live};
    };
  }
  function quoteDisplay(pane,source,minute,mark){
    const field=pane.querySelector('[data-compare-price]'),detail=pane.querySelector('[data-price-time]');
    function update(){
      const quote=source(),available=Number.isFinite(quote.value);
      field.textContent=available?number(quote.value)+' 点':'—';
      field.previousElementSibling.textContent=minute&&quote.live?'○ 最新暂价（未收盘）':'最新点位';
      detail.textContent=available?timeText(quote.time)+(minute&&quote.live?':'+String(new Date(quote.time).getUTCSeconds()).padStart(2,'0'):'')+' ET · '+quote.kind:'等待可用指数报价';
      field.title=quote.detail||detail.textContent;
      mark?.(quote);
    }
    update();
    return update;
  }
  function updateQuotes(){
    for(const [scope,view] of views)if($(scope+'-compare-pane').clientWidth)view.update();
  }
  function structureLayers(scope,structure,bars,tf,layers,x,y,left,right,gutter,lo,hi,reference){
    const times=bars.map(b=>Date.parse(b.time)),last=times.length-1;
    // Project on the actual stock time slots so holidays and missing quotes use the same axis.
    function timeX(time){
      const stamp=Date.parse(time);
      if(stamp<times[0])return left;
      const i=times.findIndex(t=>t>=stamp);
      return i<0?right:x(i);
    }
    const local=[],bands=new Map(),graphics=[];
    function stroke(x1,v1,x2,v2,color,hint){
      const d='M'+x1+' '+y(v1)+'L'+x2+' '+y(v2);
      graphics.push('<g data-compare-hint="'+esc(hint)+'"><path d="'+d+'" fill="none" stroke="'+color+'" stroke-dasharray="5 3"/><path d="'+d+'" fill="none" stroke="transparent" stroke-width="8"/></g>');
    }
    function band(name,start,end,low,high,color){
      if(Date.parse(end)<times[0]||Date.parse(start)>times[last])return;
      const a=timeX(start),b=timeX(end),hint=name+' · '+number(low)+'–'+number(high)+' 点';
      graphics.push('<rect x="'+a+'" y="'+y(high)+'" width="'+Math.max(0,b-a)+'" height="'+(y(low)-y(high))+'" fill="'+color+'" opacity=".08" pointer-events="none"/>');
      stroke(a,high,b,high,color,hint+' · 上沿');
      stroke(a,low,b,low,color,hint+' · 下沿');
    }
    for(const [name,start,v1,end,v2,meta] of structure.lines||[]){
      if(Date.parse(end)<times[0]||Date.parse(start)>times[last])continue;
      if(meta?.strength){
        if(layers.local&&layers.grades.local.has(meta.strength)){
          local.push({side:name.startsWith('支撑')?'支撑':'阻力',price:v1,from:timeX(start),grade:meta.strength,tf,
            rank:['5m','15m','30m','60m','4h','1D','1W','1M'].indexOf(tf),
            tip:'指数本周期 · '+tf+' '+name+' · '+number(v1)+' 点'+levelHint(meta)});
        }
      }else if(name.includes('平台')&&layers.local){
        const key=name.replace(/上沿|下沿/,'').trim();
        const box=bands.get(key)||{start,end};
        box[name.includes('上沿')?'high':'low']=v1;bands.set(key,box);
      }else if(!name.includes('平台')&&(layers.local||layers.channel)){
        const t1=Date.parse(start),t2=Date.parse(end);
        const first=t1<times[0]&&t2>t1?v1+(v2-v1)*(times[0]-t1)/(t2-t1):v1;
        stroke(timeX(start),first,timeX(end),v2,'var(--blue)',name+' · '+number(first)+' → '+number(v2)+' 点');
      }
    }
    for(const [name,b] of bands)if(Number.isFinite(b.low)&&Number.isFinite(b.high))band(name,b.start,b.end,b.low,b.high,'var(--purple)');
    if(layers.boxes)for(const b of structure.boxes||[])band('分时平台',b.start,b.end,b.bottom,b.top,'var(--purple)');
    if(layers.opening)for(const b of structure.opening||[])band('开盘 15 分钟区间',b.start,b.end,b.low,b.high,'var(--yellow)');
    const levels=levelOverlay(layers.cross?structure.zones:[],local,lo,hi,y,left,right,gutter,'data-compare-hint',layers.grades.cross,reference,null,timeX,'点');
    const id='compare-clip-'+scope;
    return '<defs><clipPath id="'+id+'"><rect x="'+left+'" y="'+y(hi)+'" width="'+(right-left)+'" height="'+(y(lo)-y(hi))+'"/></clipPath></defs><g clip-path="url(#'+id+')">'+graphics.join('')+levels.lines+'</g>'+levels.labels;
  }
  function draw(scope,symbol,tf,bars,positions,count,layers,onCursor){
    const pane=$(scope+'-compare-pane');
    if(pane.hidden)return;
    const setting=pref(scope),selector=$(setting+'-index-benchmark'),etf=selector.value;
    const sessions=(tf==='minute'||intradayView.periods[tf])?window.chartSessions?.():null;
    if(scope==='minute')followQuote(location.hash==='#intraday'&&state?.items.some(s=>s.symbol===etf)?etf:'');
    const heading=selector.selectedOptions[0].text+' '+indexLabels[etf][1];
    const title='<div class="compare-heading"><strong>'+esc(heading)+'</strong><div class="compare-price"><small>最新点位</small> <b data-compare-price></b><small data-price-time></small></div><button type="button" class="text-button" data-close-comparison="'+scope+'" aria-label="关闭指数对照图">关闭</button></div>';
    if(!bars.length){
      pane.innerHTML=title+'<p>当前视窗没有同期行情</p>';
      views.set(scope,{update:quoteDisplay(pane,quoteSource(etf,null,tf),tf==='minute')});return;
    }
    const record=read(scope,etf,tf,sessions,bars.at(-1)),data=record.data;
    clearTimeout(timers.get(scope));
    if(!record.pending)timers.set(scope,setTimeout(()=>{
      if(pane.clientWidth&&enabled(scope))document.dispatchEvent(new Event('index-levels-ready'));
    },Math.max(1000,record.expires-Date.now()+100)));
    const {values,curves}=data?align(data,bars,tf,sessions):{values:[],curves:[]};
    const source=quoteSource(etf,data,tf);
    if(!values.some(Boolean)){
      pane.innerHTML=title+'<p>'+esc(record.error||data?.warnings.join(' · ')||(data?'当前视窗没有同期指数行情':'正在读取指数行情…'))+'</p>';
      views.set(scope,{update:quoteDisplay(pane,source,tf==='minute')});return;
    }
    const defaultIndex=values.findLastIndex(Boolean),structure=data.structure||{};
    const width=Math.max(150,pane.clientWidth-20),height=tf==='minute'?(width<600?315:400):Math.max(220,($(scope==='market'?'chart':'study-candles').clientHeight||400)-100);
    const gutter=layers.cross||layers.local?levelGutter(width):0;
    const L=8,R=65+gutter,T=12,B=25,step=(width-L-R)/Math.max(1,count);
    const x=i=>L+positions[i]*step;
    const valid=values.filter(Boolean),minute=tf==='minute';
    const latest=layers.latest&&(!sessions?.data||sessions.data.trade_date===sessions.data.latest_trade_date);
    const lastClose=values[defaultIndex],closedAt=Date.parse(lastClose.time)+intradayView.span(lastClose)*60000;
    function liveSlot(quote){
      if(!minute||!latest||!quote.live||!Number.isFinite(quote.value))return null;
      const start=Math.floor(Date.parse(quote.time)/60000)*60000;
      if(start<closedAt)return null;
      const slot=layers.quoteSlot(start);
      return slot>=0&&slot<=count+.5?Math.min(slot,count):null;
    }
    const scaleValues=curves.filter(c=>c.scale).flatMap(c=>c.values.filter(Number.isFinite));
    const firstQuote=source();
    if(liveSlot(firstQuote)!=null)scaleValues.push(firstQuote.value);
    let lo=Math.min(...valid.map(b=>minute?b.close:b.low),...scaleValues);
    let hi=Math.max(...valid.map(b=>minute?b.close:b.high),...scaleValues);
    const pad=Math.max((hi-lo)*.09,hi*.0001);lo-=pad;hi+=pad;
    const y=p=>T+(hi-p)/(hi-lo)*(height-T-B);
    let svg='<svg viewBox="0 0 '+width+' '+height+'" role="img" aria-label="'+esc(heading)+'估算点数走势">';
    for(let j=0;j<5;j++){
      const v=lo+(hi-lo)*j/4;
      svg+='<path d="M'+L+' '+y(v)+'H'+(width-R)+'" stroke="var(--grid)"/><text x="'+(width-61)+'" y="'+(y(v)+4)+'">'+number(v)+'</text>';
    }
    let path='',end=null;
    values.forEach((b,i)=>{
      if(!b)return;
      if(minute){
        const t=Date.parse(b.time);
        path+=(t===end?'L':'M')+x(i)+' '+y(b.close)+' ';
        if(t!==end)svg+='<circle cx="'+x(i)+'" cy="'+y(b.close)+'" r="2" fill="var(--blue)"/>';
        end=t+(b.interval||1)*60000;
      }else{
        const color=b.close>=b.open?'var(--up)':'var(--down)';
        svg+='<g stroke="'+color+'" opacity="'+(b.complete===false?.55:1)+'"><path d="M'+x(i)+' '+y(b.high)+'V'+y(b.low)+'"/><path stroke-width="'+Math.max(1,step*.6)+'" d="M'+x(i)+' '+y(b.open)+'v'+(y(b.close)-y(b.open)||1)+'"/></g>';
      }
    });
    if(path)svg+='<path d="'+path+'" fill="none" stroke="var(--blue)" stroke-width="1.6"/>';
    const overlays=structureLayers(scope,structure,bars,tf,layers,x,y,L,width-R,gutter,lo,hi,values[defaultIndex].close);
    svg+=overlays;
    svg+='<g clip-path="url(#compare-clip-'+scope+')">';
    curves.forEach((curve,k)=>{
      let path='',prev=null,dots='';
      curve.values.forEach((v,i)=>{
        const b=values[i];
        if(!b||!Number.isFinite(v)){prev=null;return}
        const join=prev&&(!minute||((prev.session||'regular')===(b.session||'regular')&&
          Date.parse(b.time)===Date.parse(prev.time)+intradayView.span(prev)*60000));
        if(!join)dots+='<circle cx="'+x(i)+'" cy="'+y(v)+'" r="1.5" fill="'+curve.color+'"/>';
        path+=join&&curve.daily&&tf!=='1D'?'H'+x(i)+'V'+y(v):(join?'L':'M')+x(i)+' '+y(v);
        prev=b;
      });
      if(path)svg+='<g data-compare-curve="'+k+'">'+dots+'<path d="'+path+'" fill="none" stroke="'+curve.color+'" stroke-width="1.4"/><path d="'+path+'" fill="none" stroke="transparent" stroke-width="7"/></g>';
    });
    svg+='</g>';
    if(minute){
      svg+='<circle cx="'+x(defaultIndex)+'" cy="'+y(lastClose.close)+'" r="3" fill="var(--blue)" data-compare-hint="最近已收盘 · '+number(lastClose.close)+' 点"/>'+
        '<g data-live-end visibility="hidden"><line stroke="var(--accent)" stroke-width="1.7" stroke-dasharray="4 3"/><circle r="4.5" fill="var(--surface)" stroke="var(--accent)" stroke-width="2"/></g>';
    }
    for(const i of new Set([0,Math.floor((bars.length-1)/2),bars.length-1])){
      const label=minute||intradayView.periods[tf]?bars[i].time.slice(11,16):bars[i].time.slice(2,10);
      svg+='<text x="'+x(i)+'" y="'+(height-5)+'" text-anchor="'+(i===0?'start':i===bars.length-1?'end':'middle')+'">'+label+'</text>';
    }
    svg+='<g data-compare-marker pointer-events="none"><line x1="'+L+'" x2="'+(width-R)+'" stroke="var(--accent)" stroke-dasharray="3 4" opacity=".72"/><rect x="'+(width-65)+'" y="-14" width="64" height="28" rx="3" fill="var(--accent)"/><text data-marker-kind x="'+(width-33)+'" y="-3" text-anchor="middle" style="fill:var(--bg);font-size:9px"></text><text data-marker-value x="'+(width-33)+'" y="9" text-anchor="middle" style="fill:var(--bg);font-weight:bold"></text></g>';
    svg+='<line data-compare-guide visibility="hidden" y1="'+T+'" y2="'+(height-B)+'" stroke="var(--axis)" stroke-dasharray="3 3"/></svg>';
    const closedLabel=minute?'<p class="compare-closed"><b>● '+(latest?'最近':'视窗末根')+' '+intradayView.span(lastClose)+' 分钟收盘</b>　'+number(lastClose.close)+' 点 · '+timeText(closedAt)+' ET <span data-quote-wait></span></p>':'';
    pane.innerHTML=title+'<small>'+etf+' ETF 换算 · '+(minute?'VWAP 按 '+etf+' 成交量估算，各时段分别累计':'与左图同周期')+' · 点</small>'+closedLabel+'<p data-compare-reading></p><div class="compare-averages"></div>'+svg+
      '<output class="chart-tip" data-compare-tip hidden></output>'+
      (record.error||data.warnings.length?'<small>'+esc(record.error||data.warnings.join(' · '))+'</small>':'');
    const guide=pane.querySelector('[data-compare-guide]'),reading=pane.querySelector('[data-compare-reading]');
    const legend=pane.querySelector('.compare-averages');
    legend.innerHTML=curves.map(c=>'<span style="--line-color:'+c.color+'">'+esc(c.label)+' <b></b></span>').join('');
    const labels=[...legend.querySelectorAll('b')];
    let provisional=null;
    function focus(i){
      const show=i>=0&&i<bars.length;
      guide.setAttribute('visibility',show?'visible':'hidden');
      if(show){guide.setAttribute('x1',x(i));guide.setAttribute('x2',x(i))}
      const n=show?i:defaultIndex,b=values[n],s=bars[n];
      const span=minute?intradayView.span(s):0;
      const stamp=minute?timeText(Date.parse(s.time)+span*60000):chartStamp(s.time,tf);
      curves.forEach((c,k)=>{const v=c.values[n];labels[k].textContent=Number.isFinite(v)?number(v)+' 点':'—'});
      if(show&&provisional&&Math.floor(positions[n])===Math.floor(provisional.slot)&&!b){
        reading.textContent=provisional.hint;
        return;
      }
      reading.textContent=stamp+' ET · '+(intradayView.labels[s.session||'regular'])+'　'+(b?(b.complete===false?'暂价 ':'收 ')+number(b.close)+' 点'+(minute?'（'+(b.interval||1)+' 分钟）':''):'缺少同期指数报价')+'　'+symbol+' $'+number(s.close);
    }
    const plot=pane.querySelector('svg'),tip=pane.querySelector('[data-compare-tip]');
    const marker=plot.querySelector('[data-compare-marker]');
    const liveEnd=plot.querySelector('[data-live-end]');
    const wait=pane.querySelector('[data-quote-wait]');
    function mark(quote){
      const value=Number.isFinite(quote.value)?quote.value:null;
      if(liveEnd){
        const slot=liveSlot(quote),show=slot!=null&&value>=lo&&value<=hi;
        liveEnd.style.display=show?'':'none';
        liveEnd.setAttribute('visibility',show?'visible':'hidden');
        wait.textContent=show?'':!latest?'· 查看历史区间':
          !stateReachable||!state?.connected||quotePacket?.connected===false?'· 行情连接中断':
          !state.market?.open?'· 常规盘已结束':
          quote.live&&Date.parse(quote.time)>=closedAt&&slot==null?'· 最新报价在视窗外':
          '· 等待 '+etf+' 可用的新报价';
        provisional=null;
        if(slot!=null&&!show){
          // Refit the price axis when a new quote moves beyond the current plot.
          requestAnimationFrame(()=>{if(plot.isConnected)document.dispatchEvent(new Event('index-levels-ready'))});
        }
        if(show){
          const xx=L+slot*step,yy=y(value),dot=liveEnd.querySelector('circle'),line=liveEnd.querySelector('line');
          dot.setAttribute('cx',xx);dot.setAttribute('cy',yy);
          const adjacent=Math.floor(Date.parse(quote.time)/60000)*60000===closedAt&&(lastClose.session||'regular')==='regular';
          line.setAttribute('visibility',adjacent?'visible':'hidden');
          line.setAttribute('x1',x(defaultIndex));line.setAttribute('y1',y(lastClose.close));
          line.setAttribute('x2',xx);line.setAttribute('y2',yy);
          const hint='最新暂价 · '+number(value)+' 点 · '+pane.querySelector('[data-price-time]').textContent+' · 本分钟未收盘';
          liveEnd.dataset.compareHint=hint;
          provisional={slot,hint};
        }
      }
      const price=latest&&value!=null?value:values[defaultIndex].close;
      const label=latest&&value!=null?'最新点位':'视窗末价';
      const outside=price>hi||price<lo;
      const yy=Math.min(height-B,Math.max(T,y(price)));
      marker.setAttribute('transform','translate(0 '+yy+')');
      marker.querySelector('line').style.display=outside?'none':'';
      marker.querySelector('[data-marker-kind]').textContent=label;
      marker.querySelector('[data-marker-value]').textContent=(outside?(price>hi?'↑':'↓'):'')+number(price);
    }
    const current={bars,focus,over:null,update:quoteDisplay(pane,source,minute,mark)};
    plot.onpointermove=e=>{
      const px=(e.clientX-plot.getBoundingClientRect().left)*width/plot.getBoundingClientRect().width;
      const slot=Math.floor((px-L)/step),i=positions.findIndex(p=>Math.floor(p)===slot);
      current.over=bars[i]?.time;focus(i);onCursor(i);
      const curve=curves[e.target.closest('[data-compare-curve]')?.dataset.compareCurve];
      const hint=Number.isFinite(curve?.values[i])?curve.label+' · '+number(curve.values[i])+' 点':e.target.closest('[data-compare-hint]')?.dataset.compareHint;
      tip.hidden=!hint;
      if(hint){
        tip.textContent=hint;
        const r=pane.getBoundingClientRect();
        tip.style.left=Math.max(0,Math.min(e.clientX-r.left+10,r.width-tip.offsetWidth))+'px';
        tip.style.top=Math.max(0,Math.min(e.clientY-r.top+10,r.height-tip.offsetHeight))+'px';
      }
    };
    plot.onpointerleave=()=>{tip.hidden=true;current.over=null;focus(-1);onCursor(-1)};
    current.over=pane.matches(':hover')?views.get(scope)?.over:null;
    views.set(scope,current);
    hover(scope,current.over);
  }
  return {enabled,layout,draw,hover,controls,updateQuotes};
})();
