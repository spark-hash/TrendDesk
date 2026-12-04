'use strict';
(() => {
  const panel=$('extended-panel'), enabled=$('extended-enabled'), filter=$('extended-filter'), day=$('extended-date');
  const labels={overnight:'夜盘',pre:'盘前',regular:'常规盘',post:'盘后'};
  const prefs=()=>new URLSearchParams({rsi_period:$('minute-rsi-period').value,oversold:$('minute-oversold').value});
  const queryKey=()=>[selected,day.value,prefs()].join('/');
  function changed(reset=false){document.dispatchEvent(new CustomEvent('trenddesk-sessions',{detail:{reset}}))}
  window.chartSessions=()=>enabled.checked&&mode==='live'&&key===queryKey()?
    {data,bars:visibleBars,sessions:[...(data?.previous_chart?.sessions||[]),...(data?.sessions||[])],
      filter:filter.value,day:day.value,labels}:null;
  let data=null,visibleBars=[],key='',requestId=0,analysisId=0,pending=false,nextRead=0,busy=false;
  enabled.checked=localStorage.getItem('td-extended-hours')!=='off';
  function selection(){
    return (data?.sessions||[]).filter(s=>intradayView.shown(s.id,filter.value));
  }
  function asOf(){return selection().filter(s=>filter.value==='all'||s.id===filter.value).map(s=>s.as_of||'').sort().at(-1)||''}
  function clearAnswer(){analysisId++;busy=false;$('extended-answer').textContent=''}
  let cardKey='',cardSeq=0,cardBusy=false,cardHTML='';
  function studySession(){
    if(!data)return null;
    if(filter.value!=='all')return data.sessions.find(s=>s.id===filter.value);
    const active=data.trade_date===data.latest_trade_date&&data.sessions.find(s=>s.label===data.clock);
    return active||data.sessions.filter(s=>s.count).at(-1)||data.sessions[0];
  }
  function paintCards(){
    const box=$('session-studies'),s=studySession();
    box.hidden=location.hash!=='#intraday'||!enabled.checked||mode!=='live';
    const snapshot=box.hidden?'':[key,filter.value,s?.id,s?.as_of,s?.status,data?.clock,data?.error].join('/');
    if(cardKey!==snapshot){cardKey=snapshot;cardSeq++;cardBusy=false;aiReading.show('session-study-answer',null)}
    if(box.hidden)return;
    box.querySelector('h3').textContent=(activeIndex()?selected+' ETF · ':'')+'分时指标分析';
    $('session-study-select').value=filter.value;
    const notice=$('session-study-status');
    notice.dataset.extended=String(!!s&&s.id!=='regular');
    notice.textContent=s?[data.trade_date+' 交易日 · '+s.label+' · 5 分钟'+(s.id!=='regular'?' · 非常规时段，仅供观察':' · 盘中行情'),
      s.as_of?'截至 '+chartStamp(s.as_of,'5m')+' ET':'暂无已收盘数据',s.status,
      '查询时市场为'+data.clock+'（'+(data.clock==='常规盘'?'盘中':'非盘中')+'）',data.error].filter(Boolean).join(' · '):'等待读取所选交易日的时段行情';
    const entries=Object.entries(s?.indicators||{});
    const button=(focus,label)=>'<button class="text-button" data-session-ai="'+esc(focus)+'"'+(cardBusy||data?.error?' disabled':'')+'>'+esc(label)+'</button>';
    const tail=data?.bars?.filter(b=>b.session===s?.id).at(-1);
    const metrics={minutes:tail?[{...tail,vwap:s.indicators?.vwap?.value}]:[]};
    const html=entries.length?button('all','AI 解读'+s.label+'全部指标 ↗')+'<section class="minute-card-group"><div>'+
      entries.map(([id,c])=>'<article><div class="rule-heading"><h4>'+esc(c.title)+'</h4>'+button(id,'AI 解读')+'</div><strong>'+esc(c.status)+'</strong> '+
        gradeBadge(studyGrade(id,c,metrics,'intraday'))+c.facts.map(f=>'<p>'+esc(f)+'</p>').join('')+'</article>').join('')+'</div></section>':'';
    if(html!==cardHTML){cardHTML=html;$('session-study-cards').innerHTML=html}
  }
  $('session-study-select').onchange=e=>{filter.value=e.target.value;filter.onchange()};
  $('session-study-cards').onclick=async e=>{
    const btn=e.target.closest('[data-session-ai]'),s=studySession();
    if(!btn||!s?.count||cardBusy||data?.error)return;
    const focus=btn.dataset.sessionAi,seq=++cardSeq,params=prefs();
    for(const [k,v] of Object.entries({day:data.trade_date,as_of:s.as_of,session:s.id,indicator:focus,profile:$('study-profile').value}))params.set(k,v);
    const title=selected+' · '+s.label+' · '+(focus==='all'?'全部指标':s.indicators[focus].title);
    cardBusy=true;paintCards();aiReading.show('session-study-answer',{title,pending:'正在解读所选时段指标…'});
    try{
      const answer=await request('/api/extended-hours/'+encodeURIComponent(selected)+'/analysis?'+params,'POST',undefined,210000);
      document.dispatchEvent(new Event('trenddesk-ai-usage'));
      if(seq===cardSeq)aiReading.show('session-study-answer',{title,context:aiReading.stamp(answer.as_of),answer});
    }catch(err){if(seq===cardSeq)aiReading.show('session-study-answer',{title,error:err.message})}
    finally{if(seq===cardSeq){cardBusy=false;paintCards()}}
  };
  function paint(){
    const selectedSessions=selection();
    visibleBars=[...(data?.previous_chart?.bars||[]),...(data?.bars||[])].filter(b=>intradayView.shown(b.session,filter.value));
    const forming=data?.forming;
    if(forming&&intradayView.shown(forming.session,filter.value)&&(!visibleBars.length||visibleBars.at(-1).time<forming.time))visibleBars.push(forming);
    $('extended-sessions').replaceChildren(...selectedSessions.map(s=>{
      const badge=document.createElement('span');badge.dataset.session=s.id;
      const span=s.start.slice(0,10)!==s.end.slice(0,10)
        ? chartStamp(s.start,'5m')+'–'+chartStamp(s.end,'5m') : s.start.slice(11,16)+'–'+s.end.slice(11,16);
      badge.textContent=s.label+' '+span+' · '+(s.count?s.count+' 根':s.status);
      badge.title=s.start+' 至 '+s.end+' · '+s.status;
      return badge;
    }));
    $('extended-status').textContent=data
      ? [(data.trade_date===data.latest_trade_date?'最近交易日':'历史交易日')+' '+data.trade_date+' · '+data.symbol+' · '+data.source,
        '所选行情：'+(labels[filter.value]||'全部时段')+' · '+(asOf()?'已收盘至 '+chartStamp(asOf(),'5m')+' ET':'暂无已收盘数据')+(visibleBars.at(-1)?.complete===false?' · 末根实时形成中':''),
        data.previous_chart?.bars.length?'图表左侧接续上一交易日 '+data.previous_chart.trade_date+' 的行情':'',
        '当前市场时段：'+data.clock+' · '+chartStamp(data.checked_at,'5m')+' ET',
        selectedSessions.filter(s=>s.status==='最近数据滞后').map(s=>s.label+'数据滞后').join('、'),data.error||data.live_error].filter(Boolean).join('\n')
      : '正在读取 OpenD 全时段行情…';
    $('extended-ai').disabled=busy||!asOf()||!!data?.error;
    $('extended-ai').textContent='AI 解读'+(labels[filter.value]||'全部时段');
    paintCards();changed();
  }
  function target(){
    const route=location.hash.slice(1)||'market';
    if(route==='market')return $('market-strengths');
    if(route==='intraday')return $('minute-session-slot');
    if(route==='studies')return $('study-options');
    return null;
  }
  async function sync(){
    const after=target();
    if(after&&after.nextElementSibling!==panel)after.after(panel);
    panel.hidden=!after||mode!=='live';
    const active=!panel.hidden&&enabled.checked;
    $('extended-body').hidden=!active;
    const next=active?queryKey():'';
    if(next!==key){
      key=next;requestId++;pending=false;nextRead=0;data=null;visibleBars=[];clearAnswer();
      if(active)paint();changed(true);
    }
    paintCards();
    if(!active||pending||Date.now()<nextRead||document.hidden)return;
    pending=true;
    const id=++requestId;
    try{
      const params=prefs();if(day.value)params.set('day',day.value);
      const result=await request('/api/extended-hours/'+encodeURIComponent(selected)+'?'+params,'GET',undefined,45000);
      if(requestId!==id)return;
      const previous=asOf(),clock=data?.clock;
      data=result;
      if(previous!==asOf()||clock!==data.clock||data.error)clearAnswer();
      paint();
    }catch(err){
      if(id!==requestId)return;
      data=null;clearAnswer();paint();$('session-study-status').textContent=$('extended-status').textContent='读取失败 · '+err.message;
    }finally{if(id===requestId){pending=false;nextRead=Date.now()+(data?.trade_date===data?.latest_trade_date&&data?.clock!=='休市'?3500:30000)}}
  }
  enabled.onchange=()=>{
    localStorage.setItem('td-extended-hours',enabled.checked?'on':'off');
    sync();
  };
  filter.onchange=()=>{clearAnswer();paint();changed(true)};
  day.onchange=sync;
  document.addEventListener('trenddesk-rsi',()=>{clearAnswer();sync()});
  $('extended-latest').onclick=()=>{day.value='';nextRead=0;sync()};
  $('extended-ai').onclick=async()=>{
    if(busy||!asOf()||!data||data.symbol!==selected)return;
    const id=++analysisId,params=new URLSearchParams({day:data.trade_date,as_of:asOf(),session:filter.value,profile:$('extended-profile').value});
    params.set('rsi_period',$('minute-rsi-period').value);
    params.set('oversold',$('minute-oversold').value);
    const title=selected+' · '+(labels[filter.value]||'全部时段')+'行情 · 5 分钟 RSI('+params.get('rsi_period')+')';
    busy=true;$('extended-ai').disabled=true;aiReading.show('extended-answer',{title,pending:'正在解读所选时段…'});
    try{
      const answer=await request('/api/extended-hours/'+encodeURIComponent(selected)+'/analysis?'+params,'POST',undefined,210000);
      document.dispatchEvent(new Event('trenddesk-ai-usage'));
      if(id===analysisId)aiReading.show('extended-answer',{title,context:aiReading.stamp(answer.as_of),answer});
    }catch(err){if(id===analysisId)aiReading.show('extended-answer',{title,error:err.message})}
    finally{if(id===analysisId){busy=false;paint()}}
  };
  window.syncExtendedHours=sync;
  window.addEventListener('hashchange',sync);
  document.addEventListener('visibilitychange',sync);
  sync();setInterval(sync,5000);
})();
