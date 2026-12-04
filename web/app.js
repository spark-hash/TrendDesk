'use strict';
const $=id=>document.getElementById(id);
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const number=(value,digits=2)=>value==null||!Number.isFinite(Number(value))?'—':Number(value).toLocaleString('en-US',{minimumFractionDigits:digits,maximumFractionDigits:digits});
const pct=value=>value==null?'—':`${value>=0?'+':''}${number(value)}%`;
const color=value=>value==null||value===0?'muted':value>0?'positive':'negative';
const trendColor=state=>state==='up'?'positive':state==='down'?'negative':'muted';
const updateView=history.state?.trenddeskUpdate;
if(updateView){const rest={...history.state};delete rest.trenddeskUpdate;history.replaceState(rest,'')}
let selected=updateView?.selected||localStorage.getItem('td-selected')||'NVDA',timeframe=updateView?.timeframe||'1D',mode=updateView?.mode||'live',state=null,loading=false,lastSignature='';
let toastTimer=null, stateReachable=false;
const indexEtfs={'.SPX':'VOO','.NDX':'QQQ','.IXIC':'ONEQ'};
let indexSelection=localStorage.getItem('td-market-index')||'';
function activeIndex(){
  return mode==='live'&&indexEtfs[indexSelection]===selected?indexSelection:'';
}

async function request(path,method='GET',data,timeout=15000){
  const response=await fetch(path,{method,headers:method==='GET'?{}:{'Content-Type':'application/json','X-TrendDesk':'local'},body:data===undefined?undefined:JSON.stringify(data),signal:AbortSignal.timeout(timeout)});
  if(!response.ok){let body;try{body=await response.json()}catch{body={detail:response.statusText}};throw new Error(Array.isArray(body.detail)?body.detail.map(x=>x.msg).join('；'):body.detail||'请求失败')}
  return response.json();
}
function toast(message){$('toast').textContent=message;$('toast').classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').classList.remove('show'),5000)}
function current(){return state?.items.find(item=>item.symbol===selected)}
function liveOnly(){if(mode==='demo'){toast('请先退出演示模式，再修改自选、持仓或设置。');return false}return true}
async function refresh(){
  if(loading)return;loading=true;
  const requested={selected,timeframe,mode,index:activeIndex()};
  try{
    const next=await request(`/api/state?selected=${encodeURIComponent(requested.index||selected)}&timeframe=${timeframe}&mode=${mode}&study_timeframe=${window.activeStudyPeriod?.()||''}`, 'GET', undefined, requested.index?35000:15000);
    if(requested.selected!==selected||requested.timeframe!==timeframe||requested.mode!==mode||requested.index!==activeIndex())return;
    if(requested.index&&!next.watchlist.includes(requested.index)){indexSelection='';localStorage.removeItem('td-market-index')}
    state=next;stateReachable=true;selected=next.selected;render();
  }catch(error){stateReachable=false;if(state)window.renderResearch?.();entryContext='';entryGeneration++;$('entry-summary').textContent='后台离线，暂停开仓评估';$('entry-factors').textContent='等待恢复行情';$('entry-answer').textContent='';$('entry-analyze').disabled=true;$('status-text').textContent='本地后台连接中断：'+error.message;$('status-banner').className='status-banner';$('connection-label').textContent='后台离线';$('connection-button').classList.remove('connected');$('monitor-status').textContent='后台离线 · 监控已暂停';$('data-warning').textContent='后台离线，屏幕上的价格和分析仅供历史查看。';$('chart-source').textContent='缓存画面 · 后台离线';}
  finally{loading=false;indexComparison.updateQuotes();renderSessionVolume();void dailyStudy.sync();if(!stateReachable){window.clearMinuteQuote?.();if(state){renderIndexPoints();renderWatchlist()}}if(requested.selected!==selected||requested.timeframe!==timeframe||requested.mode!==mode||requested.index!==activeIndex())refresh()}
}
function selectSymbol(symbol){
  const previousIndex=activeIndex();
  indexSelection=Object.hasOwn(indexEtfs,symbol)?symbol:'';
  localStorage.setItem('td-market-index',indexSelection);
  symbol=indexEtfs[indexSelection]||symbol;
  const changed=selected!==symbol;
  selected=symbol;renderSessionVolume();localStorage.setItem('td-selected',selected);
  if(changed||previousIndex!==activeIndex()){window.renderResearch?.();window.syncStudies?.()}
  window.syncExtendedHours?.();marketChart.reset();lastSignature='';refresh();
}
let volumeContext='',volumeRequest=0,volumeBusy=false,volumeAnswer='';
function renderSessionVolume(){
  const v=state?.selected===selected&&state?.mode==='live'&&mode==='live'?state.session_volume:null;
  const key=v?.band&&stateReachable?[selected,v.date,v.band,!!v.final,v.threshold].join('/'):'';
  if(key!==volumeContext){
    volumeContext=key;volumeRequest++;volumeBusy=false;volumeAnswer='';
  }
  for(const id of ['market-volume','minute-volume']){
    const box=$(id);
    const minute=id==='minute-volume';
    const sessions=minute||intradayView.periods[timeframe]?window.chartSessions?.():null;
    box.hidden=!v||!intradayView.includesRegular(sessions,v.date)||
      (minute&&(location.hash!=='#intraday'||window.minuteVolumeDate?.()!==v.date));
    if(box.hidden)continue;
    if(!box.querySelector('[data-reading]')){
      box.innerHTML='<div data-reading></div><div class="ai-controls"><select aria-label="成交量 AI 模式"><option value="routine">快速解读</option><option value="deep">深入分析</option></select><button class="button" type="button">AI 解读成交量</button><a class="text-button" href="/static/session-volume-replay.html" target="_blank" rel="noreferrer">三档历史命中率 ↗</a></div><div data-answer aria-live="polite"></div>';
      box.querySelector('button').onclick=()=>analyzeSessionVolume(box.querySelector('select').value);
    }
    const shares=n=>number(n,0)+' 股';
    const fields=['常规盘 '+v.date,'当日累计 '+(v.actual==null?'—':shares(v.actual))];
    if(v.as_of)fields.push(v.as_of.slice(11,19)+' ET');
    if(stateReachable&&v.estimate!=null)fields.push('预计全天 '+shares(v.estimate));
    if(v.baseline!=null)fields.push('前 20 日日均 '+shares(v.baseline));
    if(stateReachable&&v.ratio!=null){
      const delta=(v.ratio-1)*100;
      fields.push(number(v.ratio,3)+' 倍',delta===0?'与日均量相同':'较日均量'+(delta>0?'高 ':'低 ')+number(Math.abs(delta),1)+'%');
    }
    const note=v.source||(!v.samples?'':'按 '+v.samples+' 个完整交易日的 15 分钟成交节奏估算'+
        (v.aligned?' · 同长度样本不足，按开收盘进度折算':''));
    const reading={缩量:'成交比平时清淡，观察价格变化时要留意参与度。',平量:'成交处于常态区间，量能本身提供的方向线索有限。',放量:'成交明显活跃，涨跌方向需结合价格判断。'};
    const limits='缩量 < '+number(v.low_threshold,2)+' 倍 · 平量介于两档之间 · 放量 ≥ '+number(v.threshold,2)+' 倍';
    const status=esc(stateReachable?v.status:'后台离线 · 缓存成交量');
    const explanation=esc([key?reading[v.band]:'',note,limits].filter(Boolean).join(' · '));
    if(id==='minute-volume'){
      const metrics=[['当日累计',v.actual==null?'—':shares(v.actual)],['预计全天',stateReachable&&v.estimate!=null?shares(v.estimate):'—'],
        ['前 20 日日均',v.baseline!=null?shares(v.baseline):'—'],['相对日均量',stateReachable&&v.ratio!=null?number(v.ratio,3)+' 倍':'—']];
      box.querySelector('[data-reading]').innerHTML='<div class="minute-volume-heading"><h3>常规盘成交量</h3><strong>'+status+'</strong></div><small>'+
        esc(v.date+(v.as_of?' · '+v.as_of.slice(11,19)+' ET':''))+'</small><dl>'+metrics.map(([label,value])=>'<div><dt>'+label+'</dt><dd>'+esc(value)+'</dd></div>').join('')+'</dl><small>'+
        (stateReachable&&v.ratio!=null?esc(fields.at(-1))+' · ':'')+explanation+'</small>';
    }else{
      box.querySelector('[data-reading]').innerHTML='<strong>'+status+'</strong>　'+esc(fields.join(' · '))+'<small>'+explanation+'</small>';
    }
    box.querySelector('button').disabled=!key||volumeBusy;
    aiReading.show(box.querySelector('[data-answer]'),volumeAnswer);
  }
}
async function analyzeSessionVolume(profile){
  if(!volumeContext||volumeBusy)return;
  const v=state.session_volume, id=++volumeRequest;
  const query=new URLSearchParams({day:v.date,band:v.band,final:!!v.final,threshold:v.threshold,profile});
  const title=selected+' · 常规盘成交量';
  volumeBusy=true;volumeAnswer={title,pending:'正在解读成交量…'};renderSessionVolume();
  try{
    const reply=await request('/api/ai/session-volume/'+encodeURIComponent(selected)+'?'+query,'POST',undefined,210000);
    document.dispatchEvent(new Event('trenddesk-ai-usage'));
    if(id!==volumeRequest)return;
    const s=reply.volume_snapshot;
    volumeAnswer={title,context:[aiReading.stamp(s.at),s.status,number(s.ratio,2)+' 倍'].join(' · '),answer:reply};
  }catch(e){if(id===volumeRequest)volumeAnswer={title,error:e.message}}
  finally{if(id===volumeRequest){volumeBusy=false;renderSessionVolume()}}
}
window.addEventListener('hashchange',renderSessionVolume);
document.addEventListener('trenddesk-sessions',renderSessionVolume);
function render(){
  const demo=mode==='demo';
  const sessionActive=state.market.open||state.market.close_confirmation;
  const paused=sessionActive&&state.connected&&!demo?state.items.filter(item=>
    state.watchlist.includes(item.symbol)&&item.entry_score?.paused).length:0;
  $('status-text').textContent=state.message+(paused?' · '+paused+' 只自选股暂停入场评分':'');
  $('status-banner').className='status-banner'+(demo?' demo':paused?' attention':state.connected?' healthy':'');
  $('connection-label').textContent=demo?'演示预览':state.connected?'OpenD 已连接':'OpenD 未连接';
  $('connection-button').classList.toggle('connected',state.connected&&!demo);
  $('mode-toggle').textContent=demo?'退出演示':'查看演示';$('reconnect').hidden=demo;
  $('market-label').textContent=`${state.market.label} · 下一开盘 ${timeText(state.market.next_open,'Asia/Singapore')} SGT`;
  $('clock').textContent=timeText(state.now,'America/New_York')+' ET';
  $('watch-count').textContent=state.watchlist.length;
  $('monitor-count').innerHTML=`${state.watchlist.length}<small> / 50 自选股</small>`;
  const fresh=state.items.filter(x=>x.quote_fresh&&state.watchlist.includes(x.symbol)).length;
  $('monitor-status').textContent=demo?'合成数据 · 不产生提醒':!state.connected?'监控暂停 · 等待 OpenD':state.market.open||state.market.close_confirmation?`${fresh} 只报价新鲜 · 收盘确认入场`:'休市期间不生成新提醒';
  for(const symbol of ['SPY','QQQ']){
    const item=state.items.find(x=>x.symbol===symbol),t=item?.analysis.trends['1D'];
    $(`benchmark-${symbol.toLowerCase()}`).innerHTML=`<div class="market-top"><strong>${symbol}</strong><span>${symbol==='SPY'?'S&P 500 ETF':'NASDAQ 100 ETF'}</span></div><div class="market-bottom"><strong>${number(item?.price)}</strong><span class="${color(item?.change)}">${pct(item?.change)}</span></div><div class="market-caption">${demo?'演示 · ':''}${esc(t?.label||'等待数据')}</div>`;
  }
  renderWatchlist();renderStock();renderMarketChartContext();renderEntryScore();renderEvents();window.renderResearch?.();window.syncStudies?.();window.syncNavSymbol?.();window.syncJournal?.();
  const q=state.quota;$('quota-label').textContent=q?`历史额度 ${q.used} / ${q.used+q.remaining} · 本连接订阅 ${q.subscriptions}`:'实时数据由 moomoo OpenD 提供';
  $('export').hidden=demo;
}
function scoreEvidence(minute, volume) {
  if (minute) return '<div class="score-evidence"><span>1 分钟收盘 · 五项条件符合度</span><p>VWAP、MACD、RSI、分钟量能与阳线。此评分暂无对应的成交回测。</p></div>';
  const threshold = Number(volume ?? 1.5);
  const report = threshold === 1.5 ? '当前规则回测' : '默认 1.5 倍规则回测';
  return '<div class="score-evidence"><span>日线、小时、15 分钟 · 两种形态取高分</span>'+
    '<p>触发量比 ≥ '+esc(threshold)+' 倍，比较前 20 根 15 分钟线。候选同一时刻量比未启用。</p>'+
    '<a href="/static/entry-signal-replay.html#baseline" target="_blank" rel="noreferrer">'+report+' ↗</a>'+
    '<p>8 股模拟成交 · 完整信号触发后的表现</p>'+
    '<table class="score-history"><thead><tr><th>扣费后</th><th>顺势突破</th><th>回调转强</th></tr></thead><tbody>'+
    '<tr><th>盈利 / 成交</th><td>39 / 110</td><td>66 / 188</td></tr><tr><th>胜率</th><td>35.5%</td><td>35.1%</td></tr>'+
    '<tr><th>第 1 期净收益</th><td>−0.74%</td><td>−1.06%</td></tr>'+
    '<tr><th>第 2 期净收益</th><td>+0.93%</td><td>−2.31%</td></tr>'+
    '<tr><th>第 3 期净收益</th><td>−1.89%</td><td>−1.86%</td></tr></tbody></table>'+
    '<p>2025/05/29–2026/11/25，三个半年依次独立起算。组合净收益已计手续费和滑点。</p></div>';
}
let entryContext='',entryGeneration=0;
function renderEntryScore(){
  const item=current(),score=item?.entry_score;
  const context=[selected,mode,score?.snapshot_id,state?.settings?.volume_multiple].join('/');
  if(context===entryContext)return;
  entryContext=context;entryGeneration++;
  $('entry-panel').hidden=!item;
  $('entry-answer').textContent='';
  $('entry-analyze').disabled=mode!=='live'||score?.total==null;
  $('entry-evidence').innerHTML=scoreEvidence(false,state.settings?.volume_multiple);
  if(!score){$('entry-summary').textContent='等待评分数据';$('entry-factors').textContent='';return}
  const closedAt=score.as_of?timeText(score.as_of)+' ET':'';
  $('entry-summary').innerHTML=score.paused
    ? `<b class="score-paused">${esc(score.verdict)}</b>`+(score.last_close_total!=null?`<p>上次收盘评分 ${score.last_close_total}/100 · ${esc(closedAt)}</p>`:'')
    : `<strong>${score.total??'—'}<small> / 100</small></strong><b>${esc(score.verdict)}</b><p>${esc(score.setups[0]?.name||'等待历史 K 线')}${closedAt?' · '+closedAt+' 收盘':''}</p>`;
  $('entry-factors').innerHTML=score.setups.length?'<p>分别评估两种入场形态，取较高分。满足一项得该项全部分值；分数表示条件符合程度。</p>'+score.setups.map(setup=>`<h4>${esc(setup.name)} · ${setup.total}/100</h4>`+setup.rows.map(r=>`<div class="entry-factor"><strong>${r.points}/${r.limit}</strong><span>${esc(r.label)}</span><p>${esc(r.evidence)}</p></div>`).join('')).join(''):'需要已收盘的日线、小时线与 15 分钟线达到计算窗口。';
}
$('entry-analyze').onclick=async()=>{
  const item=current(),score=item?.entry_score;
  if(!stateReachable||mode!=='live'||score?.total==null||state.selected!==selected)return;
  const n=++entryGeneration;
  $('entry-analyze').disabled=true;
  const title=selected+' · 多周期做多评分';
  aiReading.show('entry-answer',{title,pending:'正在解读评分依据…'});
  const query=new URLSearchParams({profile:$('entry-profile').value,snapshot_id:score.snapshot_id});
  try{
    const a=await request('/api/ai/entry-score/'+encodeURIComponent(selected)+'?'+query,'POST',undefined,210000);
    document.dispatchEvent(new Event('trenddesk-ai-usage'));
    if(n===entryGeneration&&selected===item.symbol)aiReading.show('entry-answer',{title,context:aiReading.stamp(a.as_of),answer:a});
  }catch(err){if(n===entryGeneration)aiReading.show('entry-answer',{title,error:err.message})}
  finally{if(n===entryGeneration)$('entry-analyze').disabled=false}
};
let draggingSymbol=null,savingOrder=false;
const list=$('watchlist');
list.addEventListener('dragstart',e=>{
  const row=e.target.closest('[draggable="true"]');if(!row)return;
  draggingSymbol=row.dataset.symbol;e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',draggingSymbol);
});
function markDrop(e){
  if(!draggingSymbol)return null;
  const row=e.target.closest('[data-symbol]');
  for(const old of list.querySelectorAll('[data-drop]'))delete old.dataset.drop;
  if(!row||row.dataset.symbol===draggingSymbol)return null;
  e.preventDefault();const bounds=row.getBoundingClientRect();
  row.dataset.drop=e.clientY>=bounds.top+bounds.height/2?'after':'before';
  return row;
}
list.addEventListener('dragover',markDrop);
list.addEventListener('drop',async e=>{
  const row=markDrop(e);if(!row)return;
  const move={symbol:draggingSymbol,anchor:row.dataset.symbol,after:row.dataset.drop==='after'};
  savingOrder=true;draggingSymbol=null;
  try{state.watchlist=await request('/api/watchlist/order','PUT',move)}catch(err){toast(err.message)}
  finally{savingOrder=false;renderWatchlist();refresh()}
});
list.addEventListener('dragend',()=>{draggingSymbol=null;if(!savingOrder)renderWatchlist()});
function renderWatchlist(){
  if(draggingSymbol||savingOrder)return;
  const input=$('search').value.trim().toUpperCase();
  const query=input==='.SPY'?'.SPX':input;
  const entries=state.watchlist.filter(code=>indexEtfs[code]).map(code=>{
    const etf=indexEtfs[code],source=state.items.find(item=>item.symbol===etf);
    const reading=indexReading(source||{symbol:etf});
    return {symbol:code,name:indexLabels[etf][0],index:true,reading,analysis:{},price:reading.value};
  });
  let items=[...state.items,...entries].filter(x=>state.watchlist.includes(x.symbol)&&(x.symbol.includes(query)||x.name.toUpperCase().includes(query)));
  const sort=$('sort').value;
  const manual=sort==='default'&&mode==='live';
  if(sort==='default')items.sort((a,b)=>state.watchlist.indexOf(a.symbol)-state.watchlist.indexOf(b.symbol));
  if(sort==='distance')items.sort((a,b)=>Math.abs(a.analysis.distance??999)-Math.abs(b.analysis.distance??999));
  if(sort==='strength')items.sort((a,b)=>(b.analysis.relative_strength??-999)-(a.analysis.relative_strength??-999));
  $('watchlist').innerHTML=items.length?items.map(item=>`<button class="watch-row ${item.symbol===(activeIndex()||selected)?'selected':''}" draggable="${manual}" data-symbol="${esc(item.symbol)}" title="${esc(item.reading?.detail||item.error||item.analysis.message)}"><span class="stock-monogram" title="${manual?'按住并拖动以调整顺序':esc(item.symbol)}">${manual?'⠿':esc(item.symbol.slice(0,2))}</span><span class="watch-left"><strong>${esc(item.symbol)}</strong>${item.index?'<small>'+esc(item.name)+' · 指数</small>':`<small class="${trendColor(item.analysis.trends['1D'].state)}">${item.error?'数据获取失败':esc(item.analysis.trends['1D'].label)} · ${item.entry_score?.total==null?'待评分':'多周期 '+item.entry_score.total+' 分'}</small>`}</span><span class="watch-right"><strong>${item.index?(item.reading.value==null?'—':number(item.price)+' 点'):number(item.price)}</strong>${item.index?'<small>'+esc(item.reading.kind||'等待数据')+'</small>':`<small class="${color(item.change)}">${pct(item.change)}</small>`}</span></button>`).join(''):'<div class="empty-events"><p>没有匹配的股票</p></div>';
  $('watchlist').querySelectorAll('[data-symbol]').forEach(el=>el.onclick=()=>selectSymbol(el.dataset.symbol));
}
const indexLabels={VOO:['标普 500','.SPX'],QQQ:['纳斯达克 100','.NDX'],ONEQ:['纳斯达克综合','.IXIC']};
const anchorCache=new Map();
function loadAnchor(etf){
  let record=anchorCache.get(etf);
  if(!record){record={expires:0};anchorCache.set(etf,record)}
  if(!stateReachable||record.busy||Date.now()<record.expires)return record;
  record.busy=true;
  request('/api/index-anchor/'+etf,'GET',undefined,60000).then(data=>{
    record.data=data;record.error='';record.expires=Date.now()+(data.warning?60000:900000);
  }).catch(()=>{
    record.data=null;record.error='收盘参照暂时无法读取';record.expires=Date.now()+60000;
  }).finally(()=>{
    record.busy=false;if(state){renderIndexPoints();renderWatchlist();indexComparison.updateQuotes()}
  });
  return record;
}
function indexReading(item){
  const record=loadAnchor(item.symbol),data=record.data,a=data?.anchor;
  let price=item.price,stamp=item.quote_time,session='常规盘报价';
  const feed=item.symbol===selected?window.chartSessions?.()?.data:null;
  if(feed?.symbol===item.symbol&&feed.trade_date===feed.latest_trade_date&&!feed.error){
    const last=feed.sessions.filter(s=>s.as_of).at(-1);
    if(last&&(!stamp||Date.parse(last.as_of)>Date.parse(stamp))){
      price=last.close;stamp=last.as_of;session=last.label+' 5 分钟收盘';
    }
  }
  const bar=item.index_bar;
  if(bar&&(!a||Date.parse(bar.time)>=Date.parse(a.close_time))&&
     (!a||!stamp||Date.parse(bar.time)>Date.parse(stamp))){
    const kind=bar.complete?'日线收盘估算':'日线快照估算';
    return {value:bar.value,time:bar.time,kind,provisional:!bar.complete,detail:item.symbol+' '+kind+' · '+timeText(bar.time)+' ET · 同日收盘换算基准 '+bar.basis+
      (!stateReachable||!state?.connected?' · 缓存行情':'')+(data?.warning?' · '+data.warning:'')};
  }
  if(!a)return {detail:record.error||data?.warning||'正在核对指数与 ETF 的同日收盘价…'};
  const basis='基准 '+a.date+' · 指数 '+number(a.index_close)+' 点 ÷ '+item.symbol+' $'+number(a.etf_close);
  if(!(price>0&&Date.parse(stamp)>=Date.parse(a.close_time)))return {value:a.index_close,time:a.close_time,kind:'已发布收盘',detail:basis+' · 等待基准收盘后的 ETF 报价'};
  const value=price/a.etf_close*a.index_close;
  const status=!stateReachable||!state.connected?'后台或行情离线':Date.parse(state.now)-Date.parse(stamp)>600000?'最近可用行情':'';
  const detail=[session+' $'+number(price),timeText(stamp)+' ET',status,basis,
    a.date<data.expected_date?'最新共同收盘日早于上一收盘日':'',data.warning,
    session.startsWith('常规盘')?'ETF 跟踪与分红会产生偏差':'非常规时段，仅反映 ETF 交易'].filter(Boolean).join(' · ');
  return {value,time:stamp,kind:status||'ETF 估算',provisional:stamp===item.quote_time&&item.quote_fresh,detail};
}
function renderIndexPoints(){
  const code=activeIndex(),box=$('index-equivalent');
  box.hidden=!code;
  box.closest('.workbench').classList.toggle('viewing-index',!!code);
  if(!code)return;
  const reading=indexReading(current()||{symbol:selected});
  $('stock-symbol').innerHTML=esc(code)+' <span>指数点数</span>';
  $('stock-name').textContent=indexLabels[selected][0]+' · '+selected+' 跟踪估算';
  $('stock-price').textContent=reading.value==null?'—':number(reading.value)+' 点';
  $('stock-change').className='muted';
  $('stock-change').textContent=reading.kind||'等待数据';
  $('index-points-detail').textContent=reading.detail||'';
  $('remove-watch').hidden=!state?.watchlist.includes(code);
}
document.addEventListener('trenddesk-sessions',()=>{if(state){renderIndexPoints();renderWatchlist()}});
function renderStock(){
  renderIndexPoints();
  const item=current();if(!item){$('remove-watch').hidden=true;$('stock-symbol').textContent=selected;$('stock-name').textContent='请先添加到自选股';$('stock-price').textContent='—';$('chart').innerHTML='<div class="empty-chart"><h3>该代码尚未加入自选</h3><p>点击自选股列表中的 ＋，添加后开始同步。</p></div>';return}
  const a=item.analysis;
  $('stock-symbol').innerHTML=`${esc(selected)} <span>US EQUITY</span>`;
  $('stock-name').textContent=item.name;
  $('stock-price').textContent=number(item.price);
  $('stock-change').className=color(item.change);$('stock-change').textContent=mode==='demo'?`${pct(item.change)} · 演示`:item.change!=null?`${pct(item.change)} · ${timeText(item.quote_time)} ET`:'历史收盘 / 暂无报价';
  $('setup-title').textContent=a.ready?a.message:'等待足够的历史数据';
  $('setup-reason').textContent=a.trends['1D'].reason;
  $('data-warning').textContent=mode==='demo'?'合成演示数据，仅展示功能和布局。':item.error||(!state.connected?'OpenD 未连接，暂停新信号。':!item.synced?'正在同步历史数据，暂停新信号。':!state.market.open&&!state.market.close_confirmation?'当前休市，显示最近分析，不产生新提醒。':!item.quote_fresh?'报价已过期，暂停新信号。':!a.fresh?'部分周期 K 线尚未更新，暂停入场信号。':'已收盘 K 线确认 · 行情新鲜');
  $('levels').innerHTML=[['突破参考位',number(a.trigger),'emphasis'],['小时支撑',number(a.support),''],['参考保护位',number(a.stop),''],['参考 2R 目标',number(a.target_2r),''],['20 日相对 SPY',a.relative_strength==null?'等待个股与 SPY 补齐同期日线':`${number(a.relative_strength)} 个百分点`,'']].map(([name,value,cls])=>`<div class="level-row ${cls}"><span>${name}</span><strong>${value}</strong></div>`).join('');
  $('conditions').innerHTML=(a.signals.length?a.signals.map(s=>`<p>${esc(s.detail)}</p>`).join(''):'<p class="muted">本根尚无已确认信号。</p>')+'<a class="text-button" href="#research">查看短线条件与 AI 解读 ↗</a>';
  $('trend-strip').innerHTML=Object.entries(a.trends).map(([tf,t])=>`<div class="trend-item" title="${esc(t.reason)}"><span>${{'1D':'日线 · 主要趋势','60m':'小时线 · 走势结构','15m':'15 分钟 · 触发周期'}[tf]}</span><strong class="${trendColor(t.state)}"><i class="dot"></i>${esc(t.label)}</strong></div>`).join('');
  const p=item.position;
  $('position-info').innerHTML=p?`${number(p.quantity,3)} 股 · 成本 $${number(p.cost)}<br>保护 $${number(p.stop)} / 目标 $${number(p.target)}<br><span class="${color(item.price==null?null:(item.price-p.cost)*p.quantity)}">浮动盈亏 $${number(item.price==null?null:(item.price-p.cost)*p.quantity)}</span>`:'录入持仓，启用保护价和目标价提醒。';
  $('remove-watch').hidden=mode!=='live'||!state.watchlist.includes(selected);

  document.querySelectorAll('[data-tf]').forEach(b=>b.classList.toggle('active',b.dataset.tf===timeframe));
  const signature=JSON.stringify([selected,timeframe,mode,state.chart,state.structure_lines,state.cross_levels,a.support,a.resistance]);
  renderIndexPoints();
  if(signature!==lastSignature||activeIndex()){lastSignature=signature;drawChart()}
}
function timeText(value,zone='America/New_York'){
  if(!value)return '—';return new Intl.DateTimeFormat('zh-CN',{timeZone:zone,month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date(value));
}
function renderEvents(){
  let events=state.events;
  if($('event-filter').value==='selected')events=events.filter(e=>e.symbol===selected);
  if($('event-filter').value==='risk')events=events.filter(e=>['stop','target'].includes(e.kind));
  $('event-count').textContent=events.length;
  $('events').innerHTML=events.length?`<table class="events-table"><thead><tr><th>时间 · 美东</th><th>股票</th><th>信号</th><th>触发价</th><th class="detail-col">触发依据</th></tr></thead><tbody>${events.map(e=>`<tr data-id="${e.id}" tabindex="0"><td>${timeText(e.created)} ${!e.seen?'<span class="positive">●</span>':''}</td><td><strong>${esc(e.symbol)}</strong></td><td><span class="event-kind ${['stop','target'].includes(e.kind)?'risk':''}">${esc(e.title)}</span></td><td>${number(e.price)}</td><td class="detail-col">${esc(e.detail)}</td></tr>`).join('')}</tbody></table>`:`<div class="empty-events"><span>◷</span><div><p>${mode==='demo'?'演示模式不会产生或保存交易提醒':'最近 100 条提醒中没有匹配记录'}</p><small>记录会保留触发时间、价格和依据。</small></div></div>`;
  $('events').querySelectorAll('[data-id]').forEach(row=>{
    const open=()=>{const e=state.events.find(x=>x.id===Number(row.dataset.id));$('event-detail').innerHTML=`<h3>${esc(e.symbol)} · ${esc(e.title)}</h3><p>${esc(e.detail)}</p><p>触发价 $${number(e.price)}<br>美东 ${timeText(e.created)} / 新加坡 ${timeText(e.created,'Asia/Singapore')}</p>${window.conditionEvidence?.(e)||''}<details><summary>触发时的完整记录</summary><pre>${esc(JSON.stringify(e.payload,null,2))}</pre></details>`;const link=$('event-study');link.hidden=!state.items.some(item=>item.symbol===e.symbol);link.textContent='查看 '+e.symbol+' 当前信号条件 ↗';link.onclick=()=>{$('event-dialog').close();selectSymbol(e.symbol);};$('event-dialog').showModal()};row.onclick=open;row.onkeydown=e=>{if(e.key==='Enter')open()};
  });
}

const strengthStyles={
  强:{width:1.6,dash:'none',支撑:'var(--support-strong)',阻力:'var(--resist-strong)'},
  中:{width:1.1,dash:'7 4',支撑:'var(--support-medium)',阻力:'var(--resist-medium)'},
  弱:{width:.9,dash:'2 4',支撑:'var(--support-weak)',阻力:'var(--resist-weak)'}
};
function levelStyle(level){
  return strengthStyles[level?.strength]||{width:1.1,dash:'5 4'};
}
function bindStrengthFilters(scope,localId,crossId,onChange){
  const host=$(scope+'-strengths'),groups={};
  const indexId=(scope==='market'?'market':'minute')+'-index-cross';
  for(const [kind,label,masterId] of [['local','本周期',localId],['cross','跨周期',crossId],['index','指数跨周期',indexId]]){
    const group=document.createElement('fieldset');
    group.dataset.kind=kind;
    group.hidden=kind==='index';
    group.innerHTML='<legend>'+label+'</legend>';
    const allowed=new Set();
    for(const strength of Object.keys(strengthStyles)){
      const wrapper=document.createElement('label'),input=document.createElement('input');
      const key='td-strength-'+scope+'-'+kind+'-'+strength;
      input.type='checkbox';input.checked=localStorage.getItem(key)!=='off';
      if(input.checked)allowed.add(strength);
      input.onchange=()=>{
        if(input.checked)allowed.add(strength);else allowed.delete(strength);
        localStorage.setItem(key,input.checked?'on':'off');onChange();
      };
      wrapper.append(input,strength);group.append(wrapper);
    }
    host.append(group);groups[kind]=allowed;
    const master=$(masterId);
    master.addEventListener('change',()=>{group.disabled=!master.checked});
    group.disabled=localStorage.getItem('td-layer-'+masterId)==='off';
  }
  return groups;
}
function levelHint(level){
  return level?' · '+level.strength+' · '+level.touches+' 次独立测试':'';
}
function crossGrade(z){
  const evidence=Math.max(z.periods.length,z.touches);
  return evidence>=3?'强':evidence===2?'中':'弱';
}
function levelGutter(width){
  return width>=700?150:width>=420?116:width>=270?82:0;
}
function levelOverlay(zones,local,lo,hi,y,left,right,gutter,tipAttr,allowed,reference,ma,timeX,unit='美元'){
  const levels=[...local];
  const eligible=(zones||[]).filter(z=>z.price>=lo&&z.price<=hi&&allowed?.has(crossGrade(z)));
  for(const side of ['支撑','阻力']){
    const candidates=eligible.filter(z=>z.side===side);
    const near=[...candidates].sort((a,b)=>Math.abs(a.distance)-Math.abs(b.distance)).slice(0,2);
    const representatives=unit==='点'?Array.from(new Set(candidates.map(z=>z.tf)),tf=>candidates.find(z=>z.tf===tf)):[];
    for(const z of new Set([...candidates.slice(0,4),...near,...representatives])){
      const grade=crossGrade(z);
      const from=timeX?.(z.known_from||z.as_of);
      if(!Number.isFinite(from)||from>right)continue;
      levels.push({side,price:z.price,grade,tf:z.tf,rank:z.rank,from,
        tip:(unit==='点'?'指数跨周期 · ':'跨周期 · ')+z.tf+' '+grade+side+' '+number(z.price)+' · 区间 '+number(z.low)+'–'+number(z.high)+
          ' · 主周期依据：'+z.strength+' · 独立测试 '+z.touches+' 次 · 重合周期 '+z.periods.join('、')+
          ' · 距参考收盘 '+pct(z.distance)+' · '+timeText(z.as_of)+' ET'});
    }
  }
  const groups=[];
  for(const [side,past] of [['阻力',false],['支撑',false],['阻力',true],['支撑',true]]){
    const across=price=>side==='阻力'?price<reference:price>reference;
    const sorted=levels.filter(l=>l.side===side&&l.price>=lo&&l.price<=hi&&across(l.price)===past)
      .sort((a,b)=>side==='阻力'?a.price-b.price:b.price-a.price);
    let group=null,index=0;
    for(const level of sorted){
      const yy=y(level.price);
      if(!group||Math.abs(yy-group.anchor)>10){
        group={side,past,index:++index,anchor:yy,members:[]};groups.push(group);
      }
      group.members.push(level);
    }
  }
  let lines='',labels='';
  for(const g of groups){
    const members=g.members;
    const lead=[...members].sort((a,b)=>(b.rank??-1)-(a.rank??-1)||(strengthStyles[b.grade]?.width||0)-(strengthStyles[a.grade]?.width||0))[0];
    const grade=lead.grade,style=strengthStyles[grade]||strengthStyles.弱;
    const prices=members.map(m=>m.price),low=Math.min(...prices),high=Math.max(...prices);
    g.yy=y(lead.price);g.color=g.past?'var(--axis)':style[g.side];
    const range=low===high?number(low):number(low)+'–'+number(high);
    g.price=number(lead.price);g.range=range;g.grade=grade;g.tf=lead.tf;
    g.tip=(g.past?'原':'')+g.side+g.index+' · '+range+' '+unit+(members.length>1?' · '+members.length+' 项依据':'')+
      (g.past?'\n图上最新价格 '+number(reference)+' 已'+(g.side==='阻力'?'高于原阻力':'低于原支撑')+'，保留作历史参考。':'')+'\n'+members.map(m=>m.tip).join('\n');
    const from=Math.min(right,Math.max(left,...members.map(m=>m.from)));
    const height=y(low)-y(high);
    lines+=`<g ${tipAttr}="${esc(g.tip)}" data-level-side="${g.side}">`;
    if(height>0)lines+=`<rect x="${from}" y="${y(high)}" width="${right-from}" height="${height}" fill="${g.color}" opacity=".12"/>`;
    lines+=`<path d="M${from} ${g.yy}H${right}" fill="none" stroke="${g.color}" stroke-opacity="${g.past?.45:1}" stroke-width="${style.width}" stroke-dasharray="${style.dash}"/><path d="M${from} ${g.yy}H${right}" stroke="transparent" stroke-width="8"/></g>`;
  }
  if(!gutter)return {lines,labels};
  if(ma&&ma.value>=lo&&ma.value<=hi){
    const near=groups.filter(g=>!g.past&&g.side===(ma.value>reference?'阻力':'支撑'))
      .map(g=>({g,distance:Math.min(...g.members.map(m=>Math.abs(m.price-ma.value)))}))
      .filter(x=>x.distance<=ma.tolerance).sort((a,b)=>a.distance-b.distance)[0];
    if(near){near.g.ma=ma.name;near.g.tip+='\n'+ma.tip}
    else groups.push({index:0,past:false,maOnly:true,side:ma.name,yy:y(ma.value),color:ma.color,range:number(ma.value),price:number(ma.value),tip:ma.tip});
  }
  // Give nearer levels on each side first choice of the available label rows.
  const gap=23,top=y(hi)+10,bottom=y(lo)-10;
  const visible=groups.sort((a,b)=>Number(a.past)-Number(b.past)||a.index-b.index).slice(0,Math.max(0,Math.floor((bottom-top)/gap)+1)).sort((a,b)=>a.yy-b.yy);
  let prev=top-gap;
  for(const g of visible){g.center=Math.max(g.yy,prev+gap);prev=g.center}
  let next=bottom+gap;
  for(const g of [...visible].reverse()){g.center=Math.min(g.center,next-gap);next=g.center}
  for(const g of visible){
    const x=right+10,w=gutter-12,c=g.color;
    const name=g.maOnly?g.side.replace(' 日均线','日线'):(g.past?'原':'')+(gutter>=110?g.side:g.side[0])+g.index;
    const price=gutter>=145?g.range:g.price;
    const label=name+' '+price;
    const period=({'1M':'月线','1W':'周线','1D':'日线','4h':'4小时','60m':'1小时'}[g.tf]||g.tf||'').replaceAll(' ','');
    const strength=gutter>=110&&g.grade!=='未分级'?g.grade:'';
    let grade=strength||'';
    if(g.ma)grade=[g.ma.replace(' 日均线','日'),strength].filter(Boolean).join('·');
    else if(strength&&period&&gutter>=145&&g.price===g.range)grade=period+'·'+strength;
    const estimatedWidth=(s,size)=>[...s].reduce((n,ch)=>n+(ch.charCodeAt(0)>127?size:size*.6),0);
    const maxWidth=w-10-estimatedWidth(grade,11),estimated=estimatedWidth(label,12);
    const fit=estimated>maxWidth?`textLength="${maxWidth}" lengthAdjust="spacingAndGlyphs"`:'';
    labels+=`<g class="cross-label" ${tipAttr}="${esc(g.tip)}" aria-label="${esc(g.tip)}"><path d="M${right} ${g.yy}L${x} ${g.center}" stroke="${c}" fill="none"/><rect x="${x}" y="${g.center-10}" width="${w}" height="20" rx="3" stroke="${c}" fill="var(--chart-label)"/><text x="${x+4}" y="${g.center+4}" ${fit} style="fill:${c};font:600 12px sans-serif">${esc(label)}</text><text x="${x+w-3}" y="${g.center+4}" text-anchor="end" style="fill:${c};font:11px sans-serif">${esc(grade)}</text></g>`;
  }
  return {lines,labels};
}
const marketStrengths=bindStrengthFilters('market','market-lines','market-cross',drawChart);
function chartRatio(factors,time){
  const stamp=Date.parse(time)/1000;
  const pair=factors?.findLast(([at])=>at<=stamp);
  return pair&&stamp-pair[0]<=7*86400?pair[1]:null;
}
function marketModel(){
  const code=activeIndex();
  if(code){
    const data=state?.timeframe===timeframe&&state.index_chart?.code===code?state.index_chart:null;
    return {symbol:selected,index:code,factors:data?.factors||[],bars:data?.bars||[],tf:timeframe,
      lines:data?.lines||[],zones:[],
      strengths:marketStrengths,showLines:$('market-lines').checked,showCross:$('market-index-cross').checked,canScore:false};
  }
  return {
  symbol:state?.selected===selected&&state?.mode===mode&&state.timeframe===timeframe?selected:null,
  strengths:marketStrengths,
  bars:state?.timeframe===timeframe&&state?.selected===selected?state.chart:[],tf:timeframe,lines:state?.structure_lines,zones:state?.cross_levels,analysis:current()?.analysis,
  showLines:$('market-lines').checked,showCross:$('market-cross').checked,
  canScore:state?.selected===selected&&state?.timeframe===timeframe&&state?.mode===mode
  };
}
const marketChart=createPriceChart($('chart'),$('chart-info'),'market',marketModel);
function drawChart(){marketChart.draw()}
function renderMarketChartContext(){
  if(!state)return;
  const view=intradayView.periods[timeframe]&&window.chartSessions?.();
  if(activeIndex()){
    window.pointScores?.sync('market',selected,timeframe,false);
    $('chart-source').textContent=selected+' 推算 · 价格单位为点，成交量为 ETF 股数 · 各根 K 线按此前最近共同收盘换算'+(view?.data?' · '+view.data.trade_date+' '+$('extended-filter').selectedOptions[0].textContent:' · 常规盘')+(state.index_chart?.warning?' · '+state.index_chart.warning:'');
    return;
  }
  window.pointScores?.sync('market',state.selected,state.timeframe,!!state.chart?.length);
  $('chart-source').textContent=view?.data?'moomoo · '+intradayView.periods[timeframe]+' 分钟 · '+view.data.trade_date+' · '+$('extended-filter').selectedOptions[0].textContent+(view.data.previous_chart?.bars.length?' · 接续 '+view.data.previous_chart.trade_date+' 行情':''):
    mode==='demo'?'合成演示 · 前复权样式':`moomoo · 前复权 · 常规时段 · 最新 K 线 ${chartStamp(state.chart.at(-1)?.time)}${periodNote(timeframe)}${!state.connected?' · 缓存':''}${state.chart_error?' · '+state.chart_error:''}`;
}
document.addEventListener('trenddesk-sessions',renderMarketChartContext);
function chartStamp(value,tf=timeframe){if(!value)return '—';return tf==='1M'?value.slice(0,7):['1W','1D'].includes(tf)?value.slice(0,10):timeText(value)}
function periodNote(tf){
  if(tf==='4h')return ' · 09:30 ET 起算，末根截至当日收市';
  if(tf==='1M')return ' · 月内行情随交易更新';
  return '';
}
function toggleMode(){mode=mode==='live'?'demo':'live';window.syncExtendedHours?.();marketChart.reset();lastSignature='';refresh()}
$('mode-toggle').onclick=toggleMode;
function bindLayer(id,onChange,defaultOn=true){
  const input=$(id);
  const saved=localStorage.getItem('td-layer-'+id);
  input.checked=saved===null?defaultOn:saved==='on';
  input.addEventListener('change',()=>{localStorage.setItem('td-layer-'+id,input.checked?'on':'off');onChange();});
}
bindLayer('market-lines',drawChart);bindLayer('market-cross',drawChart);
bindLayer('market-index-levels',drawChart,false);
bindLayer('market-index-compare',drawChart,false);
bindLayer('market-index-cross',drawChart);
document.addEventListener('index-levels-ready',drawChart);
$('chart-reset').onclick=marketChart.reset;
document.querySelectorAll('[data-tf]').forEach(b=>b.onclick=()=>{timeframe=b.dataset.tf;marketChart.reset();renderMarketChartContext();lastSignature='';refresh()});
document.querySelector('.stock-actions a[href="#studies"]').addEventListener('click',()=>{window.setStudyPeriod(timeframe);});
document.querySelectorAll('.market-card').forEach(b=>b.onclick=()=>selectSymbol(b.dataset.symbol));
$('search').oninput=()=>state&&renderWatchlist();$('sort').onchange=()=>state&&renderWatchlist();$('event-filter').onchange=()=>state&&renderEvents();
$('about-button').onclick=async()=>{
  const version=$('about-version');
  version.textContent='正在读取…';
  $('about-dialog').showModal();
  try{
    const health=await request('/api/health','GET',undefined,5000);
    const pageBuild=document.documentElement.dataset.build;
    const details=[health.version?'v'+health.version:'服务未返回版本号'];
    if(pageBuild)details.push('页面构建 '+pageBuild.slice(0,8));
    if(health.ui_build&&health.ui_build!==pageBuild)details.push('后台已更新，关闭后自动刷新');
    version.textContent=details.join(' · ');
  }catch{version.textContent='无法连接本地服务，请重新打开「关于」重试'}
};
document.querySelectorAll('.close-dialog').forEach(b=>b.onclick=()=>b.closest('dialog').close());
document.querySelectorAll('dialog').forEach(d=>d.addEventListener('click',e=>{if(e.target===d){const r=d.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)d.close()}}));
$('add-button').onclick=()=>{if(liveOnly()){$('add-dialog').showModal();$('new-symbol').focus()}};
$('add-form').onsubmit=async e=>{e.preventDefault();try{const data=await request('/api/watchlist','POST',{symbol:$('new-symbol').value});$('add-dialog').close();$('new-symbol').value='';selectSymbol(data.symbol);toast(data.proxy_etf?'已打开独立指数 '+data.symbol+' · 由 '+data.proxy_etf+' 估算':'已添加，等待 moomoo 同步')}catch(error){toast(error.message)}};
function openSettings(){if(!state||!liveOnly())return;const s=state.settings;$('setting-port').value=s.port;$('setting-volume').value=s.volume_multiple;$('setting-near').value=s.near_percent;$('setting-notifications').checked=s.notifications;$('settings-dialog').showModal()}
$('settings-button').onclick=openSettings;$('connection-button').onclick=openSettings;
$('settings-form').onsubmit=async e=>{e.preventDefault();try{await request('/api/settings','PUT',{port:Number($('setting-port').value),volume_multiple:Number($('setting-volume').value),near_percent:Number($('setting-near').value),notifications:$('setting-notifications').checked});$('settings-dialog').close();toast('设置已保存');refresh()}catch(error){toast(error.message)}};
$('reconnect').onclick=async()=>{try{await request('/api/reconnect','POST',{});toast('正在重连并重新同步历史数据');refresh()}catch(e){toast(e.message)}};
$('rules-button').onclick=()=>$('rules-dialog').showModal();
$('remove-watch')?.addEventListener('click',async()=>{try{await request('/api/watchlist/'+encodeURIComponent(activeIndex()||selected),'DELETE');toast('已从自选移除');selectSymbol(state.watchlist.find(s=>s!==(activeIndex()||selected))||'SPY')}catch(e){toast(e.message)}});
$('position-button').onclick=()=>{if(!liveOnly()||!current())return;const p=current().position||{};$('position-title').textContent=selected+' · 持仓计划';for(const key of ['quantity','cost','stop','target'])$('position-'+key).value=p[key]??'';$('delete-position').hidden=!current().position;$('position-dialog').showModal()};
$('position-form').onsubmit=async e=>{e.preventDefault();const data={};for(const key of ['quantity','cost','stop','target'])data[key]=$('position-'+key).value?Number($('position-'+key).value):null;try{await request('/api/positions/'+encodeURIComponent(selected),'PUT',data);$('position-dialog').close();toast('持仓计划已保存');refresh()}catch(error){toast(error.message)}};
$('delete-position').onclick=async()=>{try{await request('/api/positions/'+encodeURIComponent(selected),'DELETE');$('position-dialog').close();toast('已移除持仓记录');refresh()}catch(e){toast(e.message)}};
$('ack-events').onclick=async()=>{if(!liveOnly())return;try{await request('/api/events/ack','POST',{});refresh()}catch(e){toast(e.message)}};
refresh();setInterval(refresh,4000);
