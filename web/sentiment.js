'use strict';
(() => {
  const descriptions={
    VIX:'标普 500 指数期权 · 未来 30 天',
    VXN:'纳斯达克 100 指数期权 · 未来 30 天',
    VXSMH:'费半板块参考 · 使用 SMH ETF 期权估算未来 30 天波动',
    CNN:'CNN Business · 美股综合情绪',
    BTC:'Alternative.me · 以比特币为主，每日更新'
  };
  const bands={'extreme fear':'极度恐慌',fear:'恐慌',neutral:'中性',greed:'贪婪','extreme greed':'极度贪婪'};
  const signed=v=>(v>0?'+':'')+number(v,2);
  const fmtTime=t=>new Date(t).toLocaleString('sv-SE',{timeZone:'America/New_York'})+' ET';
  const mood=code=>code==='CNN'||code==='BTC';
  let snapshot=null,nextRead=0,busy=false;
  let batch=null,quoteDue=0,quoteBusy=false,quoteFailed=false;
  let analyzing=false;
  const analysisKey=()=>[$('sentiment-window').value,$('sentiment-profile').value].join('/');
  function syncAnalysis(){
    const available=snapshot?.items.some(m=>m.value!=null&&!m.stale&&!m.error);
    $('sentiment-analyze').disabled=analyzing||busy||!available;
    $('sentiment-analyze').title=available?'使用所选窗口解读五项指标，板块按共同交易日的近一年百分位比较':'等待可用的新鲜读数';
  }
  async function analyze(){
    if($('sentiment-analyze').disabled)return;
    const key=analysisKey(),profile=$('sentiment-profile').value,select=$('sentiment-window');
    const query=new URLSearchParams({snapshot_id:snapshot.snapshot_id,profile,window:select.value});
    if(batch?.batch_id&&!quoteFailed)query.set('batch_id',batch.batch_id);
    const header={title:'市场情绪与波动',context:'点击于 '+fmtTime(Date.now())+' · '+select.selectedOptions[0].textContent+'　板块对比 · 近一年收盘'};
    analyzing=true;
    syncAnalysis();
    aiReading.show('sentiment-answer',{...header,pending:'正在比较大盘、科技和半导体的压力…'});
    try{
      const answer=await request('/api/macro/sentiment/analysis?'+query,'POST',undefined,210000);
      if(key===analysisKey())aiReading.show('sentiment-answer',{...header,answer});
      document.dispatchEvent(new Event('trenddesk-ai-usage'));
    }catch(e){
      if(key===analysisKey())aiReading.show('sentiment-answer',{...header,error:e.message});
    }finally{analyzing=false;syncAnalysis()}
  }

  function historyChart(rows){
    if(rows.length<2)return '';
    const values=rows.map(row=>row[1]),low=Math.min(...values),high=Math.max(...values);
    const x=i=>3+i*234/(rows.length-1),y=v=>high===low?19:35-32*(v-low)/(high-low);
    const points=rows.map(([,v],i)=>x(i)+','+y(v)).join(' ');
    return '<figure><figcaption>最近 '+rows.length+' 期走势 · '+rows[0][0]+' 至 '+rows.at(-1)[0]+'</figcaption>'+
      '<svg viewBox="0 0 240 38" role="img" aria-label="最近读数走势"><polyline fill="none" stroke="currentColor" stroke-width="2" points="'+points+'"/>'+
      rows.map(([d,v],i)=>'<circle cx="'+x(i)+'" cy="'+y(v)+'" r="3" fill="transparent"><title>'+d+' · '+number(v,2)+'</title></circle>').join('')+'</svg></figure>';
  }

  function card(m){
    const vol=!mood(m.code);
    const head='<h4>'+esc(m.title)+' <small>'+m.code+'</small></h4><p class="muted small">'+descriptions[m.code]+'</p>'+
      (vol?'<div class="sentiment-quote" data-vol-quote="'+m.code+'"></div>':'');
    if(m.value==null)return '<article>'+head+'<p>暂无读数 · '+esc(m.error||'等待更新')+'</p><small>最近检查 '+fmtTime(m.checked)+'</small></article>';
    const key=$('sentiment-window').value,stat=m.ranks[key],rank=stat.rank;
    const band=mood(m.code)?bands[(m.band||'').toLowerCase()]||'':rank==null?'':rank>=90?'波动预期很高':rank>=75?'波动预期偏高':rank<=10?'波动预期很低':'';
    const pressure=rank==null?null:mood(m.code)?100-rank:rank;
    const tone=pressure>=90?'high':pressure>=75?'elevated':'normal';
    const label=m.provisional?'盘中暂估百分位':'历史百分位';
    const stamp=m.updated?(m.code==='BTC'?m.updated.slice(0,16).replace('T',' ')+' UTC':fmtTime(m.updated)):m.date+' 美股日收盘（来源仅提供日期）';
    const where=stat.n?stat.start+' 至 '+stat.end+' · '+stat.n+' 个先前日值':'暂无可比日值';
    const explanation=rank==null?'':mood(m.code)?'比历史约 '+number(100-rank,1)+'% 的日子更恐慌':'波动预期高于历史约 '+number(rank,1)+'% 的交易日';
    const unit=mood(m.code)?' 分':' 点';
    return '<article data-pressure="'+tone+'">'+head+(vol?'<small>上次已发布收盘 · '+m.date+'</small>':'')+'<div class="sentiment-value"><strong>'+number(m.value,2)+'</strong> '+
      (mood(m.code)?'/ 100':'点')+(band?'　<b>'+band+'</b>':'')+'</div><div>'+label+'　<b>'+(rank==null?'样本不足':'第 '+number(rank,1)+' 百分位')+'</b></div>'+
      (explanation?'<small>'+explanation+'</small>':'')+'<small class="muted">'+where+'</small><p>'+(m.change!=null?'较前值 '+signed(m.change)+unit:'')+
      (m.week!=null?'　近'+(m.code==='BTC'?' 7 天':' 5 个交易日')+' '+signed(m.week)+unit:'')+'</p>'+
      (m.extreme_days?'<p>连续 '+m.extreme_days+' 期处于近一年读数的'+(m.ranks['1y'].rank<=10?'最低':'最高')+'一成'+(m.provisional?'（含盘中暂值）':'')+'</p>':'')+
      (m.closed?'<p>最近收盘 '+m.closed.date+' · '+number(m.closed.value,2)+' 分'+(m.closed.rank!=null?' · 近一年第 '+number(m.closed.rank,1)+' 百分位':'')+'</p>':'')+
      historyChart(m.history)+'<small>数据截至 '+stamp+(m.error?' · 上次成功数据':m.stale?' · 来源尚未发布最新期':'')+'</small>'+
      '<small>最近检查 '+fmtTime(m.checked)+' · <a href="'+esc(m.url)+'" target="_blank" rel="noreferrer">'+esc(m.source)+' ↗</a></small>'+
      (m.code==='BTC'?'<small id="crypto-countdown"></small>':'')+
      (m.code==='VXSMH'?'<small>下载历史起始 '+m.history_start+' · 2025-11-03 前为回算历史。</small>':'')+'</article>';
  }

  function drawQuotes(){
    for(const el of document.querySelectorAll('[data-vol-quote]')){
      const code=el.dataset.volQuote,q=batch?.items[code],delay=code==='VXN'?' · 约延迟 15 分钟':q?.delayed?' · 来源标为延迟':'';
      let label;
      if(quoteFailed)label='盘中行情检查失败';
      else if(!batch)label='正在读取盘中报价';
      else if(!batch.open)label='常规盘休市';
      else if(!q)label='尚无本交易时段的有效报价';
      else label=q.stale?'最近盘中报价 · 缓存或滞后':'盘中报价';
      const daily=snapshot?.items.find(m=>m.code===code);
      const move=q&&daily?.date===batch.previous_close_date?' · 较上次收盘 '+signed(q.value-daily.value)+' 点':'';
      el.textContent=label+delay+(q?'　'+number(q.value,2)+' 点 · '+fmtTime(q.at):'')+move;
    }
  }
  function countdown(){
    const el=$('crypto-countdown');
    if(!el)return;
    const btc=snapshot.items.find(m=>m.code==='BTC');
    const left=Math.ceil((Date.parse(btc?.next_update)-Date.now())/1000);
    if(!Number.isFinite(left)){el.textContent='下次发布时间待来源确认';return}
    const two=n=>String(n).padStart(2,'0');
    el.textContent=left<=0?'预计发布时间已到，等待来源发布新值':
      '距离'+(btc.estimated_schedule?'预计更新':'来源下次更新')+'　'+two(Math.floor(left/3600))+':'+two(Math.floor(left/60)%60)+':'+two(left%60);
  }
  async function loadQuotes(){
    if(quoteBusy||Date.now()<quoteDue)return;
    quoteBusy=true;
    try{
      batch=await request('/api/macro/sentiment/quotes','GET',undefined,12000);
      quoteDue=Math.max(Date.now()+300,Date.parse(batch.next_check)+100);
      quoteFailed=false;
    }catch{
      batch=null;quoteFailed=true;quoteDue=Date.now()+15000;
    }finally{quoteBusy=false;drawQuotes()}
  }

  function comparison(data){
    const stats=data.comparison;
    if(!stats){
      $('vol-comparison').textContent=$('sentiment-summary').textContent='三项共同日期不足，暂无同日压力比较。';
      return;
    }
    const order=Object.entries(stats.ranks).sort((a,b)=>b[1]-a[1]);
    const leader=order.filter(([,r])=>r===order[0][1]).map(([c])=>c).join('、');
    const cached=data.items.some(m=>!mood(m.code)&&(m.error||m.stale||m.date!==stats.date));
    const text=stats.date+' 收盘 · '+leader+' 的相对波动压力'+(order[0][1]>=80?'偏高':'排名最高')+
      '（近一年第 '+number(order[0][1],1)+' 百分位）'+(cached?' · 最近共同数据':'');
    const change=data.items.find(m=>m.code===order[0][0]&&m.date===stats.date)?.week;
    $('sentiment-summary').textContent=text+(change!=null?' · '+order[0][0]+' 比 5 个交易日前'+(change===0?'持平':(change>0?'上升 ':'下降 ')+number(Math.abs(change),2)+' 点'):'');
    $('vol-comparison').innerHTML='<h3>同日波动压力对比</h3><p>'+text+'</p>'+
      Object.entries(stats.ranks).map(([code,r])=>'<div class="sentiment-bar"><b>'+code+'</b><progress value="'+r+'" max="100" aria-label="'+code+' 历史百分位"></progress><span>'+number(r,1)+'</span></div>').join('')+
      '<small class="muted">三项均与 '+stats.start+' 起的同一组 '+stats.n+' 个交易日比较。</small>';
  }

  function render(){
    if(!snapshot)return;
    const items=snapshot.items;
    $('sentiment-vol').innerHTML=items.filter(m=>!mood(m.code)).map(card).join('');
    $('sentiment-mood').innerHTML=items.filter(m=>mood(m.code)).map(card).join('');
    $('sentiment-status').textContent=items.filter(m=>m.value!=null).length+' / 5 项有读数'+
      (items.some(m=>m.error)?' · 部分来源获取失败，可刷新重试':'')+' · 常规盘每 15 秒合并查询 CNBC 报价 · CNN 每分钟检查 · 加密情绪每日发布';
    comparison(snapshot);
    drawQuotes();countdown();
  }
  async function load(manual=false){
    if(!document.hidden&&location.hash==='#market-sentiment')void loadQuotes();
    if(busy||(!manual&&Date.now()<nextRead))return;
    busy=true;$('sentiment-refresh').disabled=true;syncAnalysis();
    try{
      snapshot=await request('/api/macro/sentiment?refresh='+manual,'GET',undefined,35000);
      const cnn=snapshot.items.find(m=>m.code==='CNN'),btc=snapshot.items.find(m=>m.code==='BTC');
      const cnnDue=Date.parse(cnn.checked)+60100;
      const btcDue=Date.parse(btc.next_update);
      const retryBtc=Number.isFinite(btcDue)&&btcDue>Date.now()?btcDue:Date.parse(btc.checked)+60100;
      nextRead=Math.max(Date.now()+1000,Math.min(cnnDue,retryBtc));
      render();
    }catch(e){
      const status='读取失败 · '+e.message;
      nextRead=Date.now()+15000;
      $('sentiment-status').textContent=status;
      if(!snapshot)$('sentiment-summary').textContent=status;
    }finally{busy=false;$('sentiment-refresh').disabled=false;syncAnalysis()}
  }
  window.loadSentiment=load;
  $('sentiment-window').onchange=()=>{aiReading.show('sentiment-answer',null);render()};
  $('sentiment-profile').onchange=()=>aiReading.show('sentiment-answer',null);
  $('sentiment-analyze').onclick=analyze;
  $('sentiment-refresh').onclick=()=>load(true);
  function tick(){
    if(document.hidden||!['#macro-section','#market-sentiment'].includes(location.hash))return;
    if(location.hash==='#market-sentiment')countdown();
    void load();
  }
  document.addEventListener('visibilitychange',tick);
  setInterval(tick,1000);
})();
