'use strict';
function priceGuide(left,right,top,bottom,low,high,axisWidth,axisX=right){
  return `<g data-price-guide data-low="${low}" data-high="${high}" data-top="${top}" data-bottom="${bottom}" visibility="hidden" pointer-events="none">
    <line x1="${left}" x2="${right}" stroke="var(--accent)" stroke-dasharray="5 3"/>
    <rect x="${axisX}" y="-9" width="${axisWidth}" height="18" rx="3" fill="var(--accent)"/>
    <text x="${axisX+axisWidth/2}" y="4" text-anchor="middle" style="fill:var(--bg);font:600 11px sans-serif"></text>
  </g>`;
}
function positionPriceGuide(svg,x,y){
  const guide=svg.querySelector('[data-price-guide]');
  if(!guide)return;
  const line=guide.querySelector('line');
  const top=Number(guide.dataset.top),bottom=Number(guide.dataset.bottom);
  const inside=x>=line.x1.baseVal.value&&x<=line.x2.baseVal.value&&y>=top&&y<=bottom;
  guide.setAttribute('visibility',inside?'visible':'hidden');
  if(!inside)return;
  const low=Number(guide.dataset.low),high=Number(guide.dataset.high);
  const price=high-(y-top)/(bottom-top)*(high-low);
  guide.setAttribute('transform','translate(0 '+y+')');
  guide.querySelector('text').textContent=number(price,high<1?4:2);
}
function createPriceChart(host,info,scope,regularModel){
  function getModel(){
    const model=regularModel(),sessions=intradayView.periods[model.tf]&&window.chartSessions?.();
    if(!sessions?.data)return model;
    if(model.index&&sessions.data.symbol!==model.symbol)return model;
    const rows=model.index?intradayView.pointRows(sessions.bars,t=>chartRatio(model.factors,t)):sessions.bars;
    const bars=intradayView.candles(model.symbol===sessions.data.symbol?model.bars||[]:[],{...sessions,bars:rows},model.tf);
    const current=model.symbol===sessions.data.symbol&&sessions.data.trade_date===sessions.data.latest_trade_date;
    return {...model,bars,sessionLabels:sessions.labels,extended:true,
      zones:model.index?[]:current?model.zones:sessions.data.cross_levels,
      showCross:model.showCross&&(!!model.index||current||!!sessions.data.cross_levels?.length),
      showLines:current&&model.showLines,patterns:current?model.patterns:[],
      sessionKey:[sessions.data.symbol,sessions.data.trade_date,sessions.data.previous_chart?.trade_date,sessions.filter,model.tf].join('/'),
      sessionStart:sessions.sessions.find(s=>intradayView.shown(s.id,sessions.filter))?.start};
  }
  const defaultCount=90;
  let chartGeometry=null,drag=null,chartCount=defaultCount,chartOffset=0,pointer=null,sessionKey='';
  const updateMA=dailyStudy.mount(host,scope,getModel,drawChart);
  function drawChart(){
    const model=getModel(),bars=model.bars||[],timeframe=model.tf;
    const unit=model.index?'点':'美元';
    if((model.sessionKey||'')!==sessionKey){
      sessionKey=model.sessionKey||'';chartOffset=0;
      chartCount=sessionKey?Math.max(25,bars.filter(b=>Date.parse(b.time)>=Date.parse(model.sessionStart)).length):defaultCount;
    }
    updateMA?.();
    if(scope==='market'){
      indexReference.controls('market',model.index);
      indexComparison.controls('market',!!model.symbol&&!model.index);
      if(model.index&&!bars.length)indexReference.structural('market',model.index,null);
    }
    const paired=indexComparison.layout(scope,!!model.symbol&&!model.index&&mode==='live'&&bars.length);
    if(scope==='market'&&!bars.length)indexReference.show('market',!!model.symbol,!!model.index,[]);
    if(!bars.length&&model.index){chartGeometry=null;info.textContent='开 —　高 —　低 —　收 —（点）';host.textContent='等待该周期的 ETF 行情和同期指数收盘基准';return}
    if(!bars.length&&model.extended){chartGeometry=null;info.textContent='全时段 · '+intradayView.periods[timeframe]+' 分钟';host.textContent='所选时段暂无行情';return}
    if(!bars.length){chartGeometry=null;info.textContent='开 —　高 —　低 —　收 —';if(scope!=='market'){host.textContent='暂无已收盘 K 线';return}host.innerHTML='<div class="empty-chart"><div class="empty-icon">⌁</div><h3>等待第一组行情</h3><p>启动并登录 Moomoo OpenD 后，历史 K 线会自动同步到这里。</p><button id="empty-demo" class="button">先看看演示界面 ↗</button></div>';$('empty-demo').onclick=toggleMode;return}
    const width=host.clientWidth||700,height=host.clientHeight||330,left=8,top=model.extended?24:12,bottom=28,volumeHeight=48,priceBottom=height-bottom-volumeHeight-15;
    const gutter=model.showLines||model.showCross?levelGutter(width):0,right=60+gutter;
    const slots=Math.min(chartCount,bars.length);
    chartOffset=Math.max(-Math.floor(slots*.8),Math.min(chartOffset,bars.length-slots));
    const start=bars.length-chartOffset-slots,visible=bars.slice(start,start+slots);
    const plotWidth=width-left-right,step=plotWidth/slots;
    const daily=updateMA&&dailyStudy.source(model);
    const curves=dailyAverages.chartCurves(bars,visible.map((_,i)=>start+i),timeframe,daily,dailyStudy.enabled,model.extended);
    const scaleValues=curves.filter(c=>c.scale).flatMap(c=>c.values.filter(Number.isFinite));
    let lo=Math.min(...visible.map(b=>b.low),...scaleValues),hi=Math.max(...visible.map(b=>b.high),...scaleValues);
    const padding=Math.max((hi-lo)*.12,hi*.001);lo-=padding;hi+=padding;
    const y=value=>top+(hi-value)/(hi-lo)*(priceBottom-top),x=i=>left+(i+.5)*step;
    const maxVolume=Math.max(1,...visible.map(b=>b.volume));
    const group=(hint,shape)=>`<g data-chart-tip="${esc(hint)}">${shape}</g>`;
    function curve(path,c,hint,dash='',weight=1.3){
      if(!path)return '';
      return group(hint,`<path d="${path}" stroke="${c}" stroke-width="${weight}" stroke-dasharray="${dash}" fill="none"/><path d="${path}" stroke="transparent" stroke-width="8" fill="none"/>`);
    }
    const localLevels=[];
    let svg=`<svg viewBox="0 0 ${width} ${height}" aria-hidden="true"><defs><clipPath id="plot-clip-${scope}"><rect x="${left}" y="${top}" width="${plotWidth}" height="${priceBottom-top}"/></clipPath></defs>`;
    for(let i=0;i<5;i++){
      const value=lo+(hi-lo)*i/4,yy=y(value);
      svg+=group('价格刻度 · '+number(value)+' '+unit,`<line x1="${left}" x2="${width-right}" y1="${yy}" y2="${yy}" stroke="var(--grid)" stroke-dasharray="2 4"/><text x="${width-50}" y="${yy+3}" fill="var(--axis)" font-size="9">${number(value)}</text>`);
    }
    let candles='';
    if(model.extended){
      for(let i=0;i<visible.length;){
        const b=visible[i];let end=i+1;
        while(end<visible.length&&visible[end].session===b.session&&
          (b.session==='overnight'||visible[end].time.slice(0,10)===b.time.slice(0,10)))end++;
        const x1=left+i*step,band=(end-i)*step;
        if(band>=30){
          const label=model.sessionLabels[b.session];
          svg+=`<text class="session-label ${b.session}" x="${x1+band/2}" y="17" text-anchor="middle">${esc(label)}</text>`;
        }
        i=end;
      }
    }
    visible.forEach((b,i)=>{
      const xx=x(i),c=b.close>=b.open?'var(--up)':'var(--down)',cw=Math.max(1,step*.62);
      if(b.session){
        if(b.session!=='regular')svg+=`<rect class="session-shade ${b.session}" x="${xx-step/2}" y="${top}" width="${step}" height="${height-bottom-top}" pointer-events="none"/>`;
        const color={overnight:'var(--purple)',pre:'var(--yellow)',regular:'var(--axis)',post:'var(--blue)'}[b.session];
        candles+=group(model.sessionLabels[b.session],`<rect x="${xx-step/2}" y="1" width="${step}" height="4" fill="${color}"/>`);
      }
      const vol=b.volume/maxVolume*volumeHeight,opacity=b.complete===false?.45:1;
      candles+=group(`影线 · 最高 ${number(b.high)} / 最低 ${number(b.low)} ${unit}`,`<line x1="${xx}" x2="${xx}" y1="${y(b.high)}" y2="${y(b.low)}" stroke="${c}" opacity="${opacity}"/><line x1="${xx}" x2="${xx}" y1="${y(b.high)}" y2="${y(b.low)}" stroke="transparent" stroke-width="5"/>`);
      candles+=group(`K 线实体 · 开 ${number(b.open)} / 收 ${number(b.close)} ${unit}${b.complete===false?' · 未收盘':''}`,`<rect x="${xx-cw/2}" y="${Math.min(y(b.open),y(b.close))}" width="${cw}" height="${Math.max(1,Math.abs(y(b.close)-y(b.open)))}" fill="${c}" opacity="${opacity}"/>`);
      if(vol>0)candles+=group(`${model.index?model.symbol+' ETF ':''}该周期成交量 · ${number(b.volume,0)} 股`,`<rect x="${xx-cw/2}" y="${height-bottom-vol}" width="${cw}" height="${vol}" fill="${c}" opacity=".28"/>`);
    });
    svg+=`<g clip-path="url(#plot-clip-${scope})">`;
    for(const c of curves){
      let path='';
      c.values.forEach((v,i)=>{if(v!=null){
        if(path&&c.daily&&timeframe!=='1D')path+='H'+x(i)+'V'+y(v);
        else path+=(path?'L':'M')+x(i)+','+y(v);
      }});
      svg+=curve(path,c.color,c.label+' · '+(c.daily?'美股常规时段已收盘日线':'当前 K 线周期的平均收盘价'),'',c.daily&&timeframe!=='1D'?1:1.3);
    }
    if(model.showLines && chartOffset<=0){
      const times=new Map(bars.map((b,i)=>[b.time,i-start]));
      for(const [label,t1,v1,t2,v2,level] of model.lines||[]){
        const i=times.get(t1),j=times.get(t2);
        if(!Number.isFinite(i)||!Number.isFinite(j)||j<i||j<0)continue;
        const channel=label.startsWith('通道'),box=label.startsWith('平台'),support=label.startsWith('支撑');
        if(level&&!model.strengths.local.has(level.strength))continue;
        const style=levelStyle(level);
        const color=channel?'var(--blue)':box?'var(--purple)':style[support?'支撑':'阻力'];
        const description=channel?'历史价格拟合的趋势边界':box?'历史整理区间的边界':support?'价格曾获得支撑的位置':'价格曾遇到阻力的位置';
        if(level&&(support||label.startsWith('阻力'))&&v1===v2){
          localLevels.push({side:support?'支撑':'阻力',price:v1,from:x(i),grade:level.strength,tf:timeframe,
            rank:['5m','15m','30m','60m','4h','1D','1W','1M'].indexOf(timeframe),
            tip:'本周期 · '+timeframe+' '+label+' · '+number(v1)+' '+unit+levelHint(level)});
          continue;
        }
        svg+=curve(`M${x(i)} ${y(v1)}L${x(j)} ${y(v2)}`,color,`本周期 · ${label} · ${description} · ${number(v1)} → ${number(v2)} ${unit}${levelHint(level)}`,style.dash,style.width);
      }
      if(!model.lines?.length&&model.strengths.local.size===3){
        const a=model.analysis;
        for(const [v,label] of [[a?.resistance,'小时阻力'],[a?.support,'小时支撑']]){
          if(v!=null)localLevels.push({side:label.slice(-2),price:v,from:x(visible.length-1),grade:'未分级',tf:'小时',tip:label+' · '+number(v)+' '+unit+' · 前 20 根小时线区间边界 · 强弱未分级'});
        }
      }
    }
    const ref=visible.at(-1).close;
    const closest=curves.filter(c=>c.daily&&Number.isFinite(c.values.at(-1))).sort((a,b)=>Math.abs(a.values.at(-1)-ref)-Math.abs(b.values.at(-1)-ref))[0];
    let ma=null;
    if(closest){
      const day=visible.at(-1).time.slice(0,10);
      const dailyIndex=timeframe==='1D'&&daily.byDate.has(day)?daily.byDate.get(day):daily.before(day);
      const atr=daily.atr(dailyIndex),value=closest.values.at(-1);
      if(atr&&Math.abs(ref-value)<=atr)ma={name:closest.label,value,color:closest.color,tolerance:atr*.25};
    }
    if(ma){
      const platform=chartOffset<=0&&model.showLines&&(model.lines||[]).find(([name,,a,,b])=>name.startsWith('平台')&&a===b&&Math.abs(a-ma.value)<=ma.tolerance);
      ma.tip=ma.name+' · '+number(ma.value)+' '+unit+(platform?' · 与'+platform[0]+' '+number(platform[2])+'重合':'');
      svg+=group(ma.tip,`<circle cx="${x(visible.length-1)}" cy="${y(ma.value)}" r="3.5" fill="${ma.color}"/>`);
    }
    const timeX=time=>{
      const index=visible.findIndex(b=>Date.parse(b.time)>=Date.parse(time));
      return index<0?x(visible.length-1)+step/2:x(index);
    };
    const grades=model.index?model.strengths.index:model.strengths?.cross;
    const zones=model.index?indexReference.structural('market',model.index,visible.at(-1),timeframe,grades):
      model.showCross&&chartOffset<=0?model.zones:[];
    const levels=levelOverlay(zones,localLevels,lo,hi,y,left,width-right,gutter,'data-chart-tip',grades,ref,ma,timeX,unit);
    svg+=levels.lines;
    if(scope==='market')svg+=indexReference.show('market',!!model.symbol,!!model.index,visible,x,y,lo,hi,step,'data-chart-tip');
    svg+='</g>'+candles+`<g clip-path="url(#plot-clip-${scope})">`;
    const timeIndex=new Map(bars.map((b,i)=>[b.time,i-start]));
    for(const [id,shape] of model.patterns||[]){
      const {points=[],neck=[],candles=[],pending}=shape.overlay;
      const color=pending?'var(--yellow)':'var(--purple)', hint=shape.title+' · '+shape.status;
      const path=anchors=>anchors.map(([t,p],i)=>(i?'L':'M')+x(timeIndex.get(t))+' '+y(p)).join(' ');
      const onChart=anchors=>anchors.length&&anchors.every(([t])=>timeIndex.has(t));
      svg+='<g data-pattern="'+esc(id)+'">';
      if(onChart(points)){
        svg+=curve(path(points),color,hint,pending?'5 4':'',2.6);
        for(const [t,p] of points)svg+=group(hint+' · 拐点 '+number(p),`<circle cx="${x(timeIndex.get(t))}" cy="${y(p)}" r="3" fill="${color}"/>`);
      }
      if(onChart(neck))svg+=curve(path(neck),color,hint+' · 颈线','9 3 2 3',2);
      if(onChart(candles)){
        const x1=x(timeIndex.get(candles[0][0]))-step*.47,x2=x(timeIndex.get(candles.at(-1)[0]))+step*.47;
        const topY=y(Math.max(...candles.map(p=>p[2])))-3,botY=y(Math.min(...candles.map(p=>p[1])))+3;
        svg+=group(hint,`<rect x="${x1}" y="${topY}" width="${x2-x1}" height="${botY-topY}" stroke="${color}" stroke-width="2" fill="${color}" fill-opacity=".12"/>`);
      }
      svg+='</g>';
    }
    const last=visible.at(-1),kind=last!==bars.at(-1)?'视窗末根':last.complete===false?'最新暂价':'末根收盘';
    const priceLabel=`${kind} · ${chartStamp(last.time,timeframe)} ET · ${number(last.close)} ${unit}`;
    svg+=curve(`M${left} ${y(last.close)}H${x(visible.length-1)}`,'var(--axis)',priceLabel,'3 4')+'</g>';
    svg+=group(priceLabel,`<rect x="${width-57}" y="${y(last.close)-13}" width="55" height="27" rx="3" fill="var(--raised)"/><text x="${width-53}" y="${y(last.close)-2}" fill="var(--axis)" font-size="9">${kind}</text><text x="${width-53}" y="${y(last.close)+10}" fill="var(--text)" font-size="11">${number(last.close)}</text>`);
    const ticks=Math.min(5,Math.max(2,Math.floor(plotWidth/95)));
    for(const index of new Set(Array.from({length:ticks},(_,i)=>Math.floor((slots-1)*i/(ticks-1))))){
      const b=visible[index];if(!b)continue;
      const label=timeframe==='1M'?b.time.slice(0,7):timeframe==='1W'||timeframe==='1D'?b.time.slice(0,10):timeText(b.time);
      svg+=group('行情时间 · '+chartStamp(b.time,getModel().tf)+' ET',`<text x="${x(index)}" y="${height-7}" text-anchor="${index===0?'start':index===slots-1?'end':'middle'}" fill="var(--axis)" font-size="9">${esc(label)}</text>`);
    }
    svg+=levels.labels;
    svg+='<line data-part="crosshair" pointer-events="none" style="display:none" y1="0" y2="'+(height-25)+'" stroke="var(--axis)" stroke-dasharray="3 4"/>';
    svg+=priceGuide(left,width-right,top,priceBottom,lo,hi,59,width-60)+'</svg><output data-part="market-tip" class="chart-tip" hidden></output>';
    host.innerHTML=svg;chartGeometry={left,right,width,height,step,visible,curves};setCandleInfo(last);
    if(paired)indexComparison.draw(scope,model.symbol,timeframe,visible,visible.map((_,i)=>i+.5),slots,{latest:visible.at(-1)===bars.at(-1),local:model.showLines,cross:model.showCross,grades:model.strengths},i=>{
      const guide=host.querySelector('[data-part="crosshair"]');
      if(!guide)return;
      guide.style.display=i<0?'none':'';
      if(i>=0){guide.setAttribute('x1',x(i));guide.setAttribute('x2',x(i))}
      setCandleInfo(i>=0?visible[i]:last);
    });
    restoreHover();
  }
  function restoreHover(){
    if(chartGeometry&&pointer){
      const target=document.elementFromPoint(pointer.x,pointer.y);
      if(target&&host.contains(target))showHover(pointer.x,pointer.y,target);
    }
  }
  function setCandleInfo(b){const model=getModel();info.textContent=`${chartStamp(b.time,model.tf)} ET ${model.index?'（点） ':''}${model.sessionLabels?.[b.session]||''}　开 ${number(b.open)}　高 ${number(b.high)}　低 ${number(b.low)}　${b.complete===false?'暂价':'收'} ${number(b.close)}　${model.index?model.symbol+' 成交量':'量'} ${number(b.volume,0)} 股`}
  host.addEventListener('wheel',e=>{if(!chartGeometry)return;e.preventDefault();const g=chartGeometry;zoom(e.deltaY>0?10:-10,(e.clientX-host.getBoundingClientRect().left-g.left)/(g.width-g.left-g.right))},{passive:false});
  function scoreMarketPoint(e){
    const g=chartGeometry;if(!g||!getModel().canScore)return;
    const px=e.clientX-host.getBoundingClientRect().left;
    const b=px>=g.left&&px<g.width-g.right?g.visible[Math.floor((px-g.left)/g.step)]:null;
    if(!b||b.complete===false){toast('请选择已收盘的 K 线');return}
    if(b.session&&b.session!=='regular'){toast('开仓评分使用常规盘已收盘 K 线');return}
    pointScores.pick(scope,b.time);
  }
  host.addEventListener('contextmenu',e=>{if(chartGeometry){e.preventDefault();scoreMarketPoint(e)}});
  host.addEventListener('pointerdown',e=>{if(!chartGeometry||e.button!==0)return;drag={x:e.clientX,y:e.clientY,moved:false,offset:chartOffset};host.setPointerCapture(e.pointerId)});
  host.addEventListener('pointerup',e=>{
    if(drag&&!drag.moved&&Math.hypot(e.clientX-drag.x,e.clientY-drag.y)<5&&getModel().canScore&&window.pointScores?.enabled(scope))scoreMarketPoint(e);
    drag=null;
    if(e.pointerType==='mouse')restoreHover();
  });
  host.addEventListener('pointercancel',()=>drag=null);
  host.addEventListener('pointermove',e=>{
    const g=chartGeometry;if(!g)return;
    pointer={x:e.clientX,y:e.clientY};
    if(drag){if(Math.hypot(e.clientX-drag.x,e.clientY-drag.y)>=5)drag.moved=true;chartOffset=drag.offset+Math.round((e.clientX-drag.x)/g.step);drawChart();return}
    showHover(e.clientX,e.clientY,e.target);
  });
  function showHover(clientX,clientY,target){
    const g=chartGeometry,r=host.getBoundingClientRect(),svg=host.querySelector('svg');
    const {x:px,y:py}=new DOMPoint(clientX,clientY).matrixTransform(svg.getScreenCTM().inverse());
    positionPriceGuide(svg,px,py);
    const index=Math.floor((px-g.left)/g.step),bar=g.visible[index],tip=host.querySelector('[data-part="market-tip"]');
    const inPlot=px>=g.left&&px<g.width-g.right;
    indexComparison.hover(scope,inPlot&&bar?bar.time:null);
    let hint=target.closest('[data-chart-tip]')?.dataset.chartTip||'';
    if(bar){
      setCandleInfo(bar);
      if(!hint)hint=info.textContent;
      for(const c of g.curves)if(hint.startsWith(c.label+' ·'))hint+=' · '+number(c.values[index])+' '+(getModel().index?'点':'美元');
    }else if(inPlot){
      info.textContent='未来区域 · 尚无 K 线或成交量';
      if(!hint)hint='未来区域 · 尚无行情数据';
    }
    if(tip){
      tip.textContent=hint;tip.hidden=!hint||!!drag;
      tip.style.left=Math.max(0,Math.min(px+12,r.width-tip.offsetWidth))+'px';
      tip.style.top=Math.max(0,Math.min(py+12,r.height-tip.offsetHeight))+'px';
    }
    const cross=host.querySelector('[data-part="crosshair"]');cross.style.display=inPlot?'':'none';
    cross.setAttribute('x1',px);cross.setAttribute('x2',px);
  }
  host.addEventListener('pointerleave',()=>{
    pointer=null;
    indexComparison.hover(scope,null);
    host.querySelector('[data-price-guide]')?.setAttribute('visibility','hidden');
    if(host.querySelector('[data-part="crosshair"]'))host.querySelector('[data-part="crosshair"]').style.display='none';
    if(host.querySelector('[data-part="market-tip"]'))host.querySelector('[data-part="market-tip"]').hidden=true;
    if(chartGeometry)setCandleInfo(chartGeometry.visible.at(-1));
  });
  function reset(){chartCount=getModel().extended?288:defaultCount;chartOffset=0;drawChart()}
  document.addEventListener('trenddesk-sessions',e=>{if(host.clientWidth&&intradayView.periods[regularModel().tf]){if(e.detail.reset)reset();else drawChart()}});
  function zoom(amount,anchor=1){
    const size=getModel().bars?.length||0,old=Math.min(size,chartCount);
    chartCount=Math.max(25,Math.min(getModel().extended?288:240,old+amount));
    chartOffset+=Math.round((old-Math.min(size,chartCount))*(1-Math.max(0,Math.min(1,anchor))));
    drawChart();
  }
  function reveal(overlay){
    const times=[...(overlay.points||[]),...(overlay.neck||[]),...(overlay.candles||[])].map(p=>p[0]);
    const bars=getModel().bars||[],first=bars.findIndex(b=>times.includes(b.time));
    if(first<0)return;
    const slots=Math.min(chartCount,bars.length),start=bars.length-chartOffset-slots;
    const last=bars.findLastIndex(b=>times.includes(b.time));
    if(first<start||last>=start+slots){chartCount=Math.min(240,Math.max(chartCount,last-first+6));chartOffset=Math.max(0,bars.length-last-4)}
  }
  host.addEventListener('dblclick',reset);
  new ResizeObserver(()=>{if(host.clientWidth)drawChart()}).observe(host);
  return {draw:drawChart,reset,zoom,reveal};
}
