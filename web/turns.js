'use strict';
(()=>{
  let key='',generation=0,checked=0,reading=null,busy=false,analyzing=false;
  const button=$('turns-ai'),answer=$('turns-answer');
  const signed=n=>(n>0?'+':'')+number(n,2);
  function origin(o){
    return (o.truncated?'已有记录至少始于 ':'首次 ')+esc(o.date)+'，收盘 '+number(o.price)+
      ' 美元，至今 '+signed(o.change_pct)+'%。';
  }
  function comparison(c){
    if(!c)return '';
    const returns=Object.entries(c.returns_5d).map(([s,v])=>esc(s)+' '+(v==null?'缺数据':signed(v)+'%')).join('　');
    const gap=c.relative_pct_points;
    const peer=c.peer?(gap==null?'行业比较缺数据。':'相对 '+esc(c.peer)+' '+signed(gap)+' 个百分点。'):'';
    return '<section><h3>市场与行业 · 近5个交易日</h3><p>'+returns+'</p><p>'+peer+
      ' 行情对照单列。AI 解读还会结合可用的财报、宏观数据和新闻。 <a href="#macro-section">查看宏观数据 ↗</a></p></section>';
  }
  function bottomDetails(w,c,symbol){
    const p=w.pattern,d=w.wick_detail,gap=c?.relative_10d_pct_points;
    const shape=p?esc(p.label):'数据不足';
    const prices=p?'参考低点 '+number(p.reference)+'（'+esc(p.date)+'），今日最低 '+number(p.low)+'，收盘 '+number(p.close)+'。':'等待完整的日线价量数据。';
    const peer=c?.peer;
    const label=gap==null?'暂无对照':gap>0?'跑赢行业':gap<0?'落后行业':'与行业持平';
    const relative=gap==null?(peer?'缺少与 '+esc(peer)+' 对齐的10日历史行情。':'尚无该标的的行业 ETF 对照。'):
      esc(symbol)+' '+signed(c.returns_10d[symbol])+'%，'+esc(peer)+' '+signed(c.returns_10d[peer])+'%。';
    const items=d?d.parts.map(b=>'<li>'+esc(b.label)+' '+esc(b.value)+' · '+number(b.points,1)+' / '+b.limit+
      ' 分。'+esc(b.rule)+'。</li>').join(''):'';
    return '<div class="bubble-axes"><div><b>今日探底形态</b><p>'+shape+'</p><small>'+prices+'</small></div>'+
      '<div><b>长下影渐进评分</b><p>'+(d?number(d.points,1)+' / 25 分':'数据不足')+'</p>'+
      (d?'<details><summary>查看四项分数</summary><ul>'+items+'</ul><p>'+
        (d.missing.length?'合计记 0 分。未达到的门槛：'+esc(d.missing.join('、'))+'。':'三项门槛均已达到，按分项合计。')+
        '</p></details>':'')+'<small>辅助读数，正式预警沿用原四项规则。</small></div>'+
      '<div><b>近10日相对行业</b><p>'+gradeBadge(grade(gap==null?0:Math.sign(gap),label,'个股涨跌幅减去行业 ETF 涨跌幅'))+
      (gap==null?'':' '+signed(gap)+' 个百分点')+'</p><small>'+relative+'</small></div></div>';
  }
  function card(r,c,symbol){
    const top=r.side==='top', tint=top?-1:1;
    const side=top?'顶部':'底部',w=r.warning,watch=r.last_warning;
    const watching=watch?.state==='观察中',warningText=w.score==null?'数据不足':w.triggered?'今天满足预警':watching?'继续观察':'今天未触发';
    const warningRows=w.factors.map(f=>'<div><b>'+esc(f.title)+'</b> '+gradeBadge(grade(f.passed?tint:0,f.passed?'25 分':'0 分',f.value))+
      '<p>'+esc(f.value)+'</p></div>').join('');
    const rows=r.factors.map(f=>'<div><b>'+esc(f.title)+'</b> '+gradeBadge(grade(f.passed?tint:0,
      f.passed==null?'缺数据':f.passed?'已满足':'未满足',f.rule))+'<p>'+esc(f.value)+'</p><small>'+
      esc(f.rule)+(r.active?' · '+(f.points??'—')+'/20 分':'')+'</small></div>').join('');
    return '<section><h3>'+side+'预警　'+gradeBadge(grade(w.triggered||watching?tint:0,warningText,'每天收盘检查四组证据'))+
      (w.score==null?'':'　'+w.score+' / 100 分')+'</h3><p>'+
      (watch?'最近一轮 · '+origin(watch)+' '+esc(watch.state)+(watch.resolved?'（'+esc(watch.resolved)+'）':'')+
       '。收盘'+(top?'高于':'低于')+' '+number(watch.reference)+' 美元为该轮失效条件。':
       w.score==null?'完整价量或波幅数据不足，暂时无法计算。':'当前可评估区间尚无预警记录。')+
      '</p>'+(top?'':bottomDetails(w,c,symbol))+'<details><summary>预警的四项依据</summary><div class="bubble-axes">'+warningRows+'</div></details>'+
      '<h3>'+(top?'下跌趋势确认':'上涨趋势确认')+'　'+gradeBadge(grade(r.level*tint,r.level===2?(top?'转弱证据较强':'转强证据较强'):r.stage,'日线价量条件'))+' '+
      (r.score!=null?r.score+' / 100 分':'')+'</h3><p>此前'+(top?'涨幅':'跌幅')+' '+number(r.swing_pct,2)+'% · 参考'+(top?'高':'低')+
      '点 '+number(r.pivot)+'（'+esc(r.pivot_date)+'）。'+(r.confirmation?origin(r.confirmation):'当前没有持续中的同向确认。')+
      '</p><p>短线观察 · '+(top?'重新站上前5日最高收盘':'跌破前5日最低收盘')+' '+number(r.local_boundary)+
      ' 美元，提示'+(top?'跌势缓和':'涨势减弱')+'。今日'+(r.local_recovery?'已越过':'尚未越过')+'。</p>'+
      '<details><summary>趋势确认的五项依据</summary><div class="bubble-axes">'+rows+'</div></details></section>';
  }
  window.syncTurns=async(force=false)=>{
    if($('turns-panel').hidden)return;
    const market=location.hash==='#market-top',code=market?'SPY':selected;
    const demo=!market&&mode!=='live',next=[market,code,demo].join('/');
    if(next!==key){
      key=next;generation++;checked=0;reading=null;busy=false;analyzing=false;
      $('turns-readings').textContent=answer.textContent=$('turns-method').textContent='';button.disabled=true;
    }
    $('turns-title').textContent=market?'市场见顶分析 · SPY':code+' · 个股见顶与见底';
    if(demo){$('turns-date').textContent='切回实时行情可查看该股已收盘的日线评分。';return}
    if(busy||(!force&&Date.now()-checked<60000))return;
    const id=generation;busy=true;
    try{
      const data=await request('/api/turns/'+encodeURIComponent(code)+'?market='+market);
      if(id!==generation)return;
      if(reading&&JSON.stringify(data)!==JSON.stringify(reading))answer.textContent='';
      reading=data;checked=Date.now();
      $('turns-date').textContent=data.error||('moomoo 前复权日线 · '+data.date+' 收盘 '+number(data.readings[0].close)+' 美元');
      $('turns-readings').innerHTML=data.readings.map(r=>card(r,data.comparison,data.symbol)).join('')+comparison(data.comparison);
      $('turns-method').textContent=data.method;button.disabled=!data.readings.length||analyzing;
    }catch(e){if(id===generation){checked=Date.now();reading=null;button.disabled=true;$('turns-date').textContent=e.message;$('turns-readings').textContent=answer.textContent=''}}
    finally{if(id===generation)busy=false}
  };
  $('turns-refresh').onclick=()=>window.syncTurns(true);
  button.onclick=async()=>{
    if(!reading?.readings.length||analyzing)return;
    const id=generation,stamp=JSON.stringify(reading);
    const query=new URLSearchParams({market:location.hash==='#market-top',profile:$('turns-profile').value,as_of:reading.date});
    const title=reading.symbol+' · 见顶见底解读',context=reading.date;
    analyzing=true;button.disabled=true;aiReading.show(answer,{title,context,pending:'正在结合价格表现和市场环境解读…'});
    try{
      const data=await request('/api/turns/'+encodeURIComponent(reading.symbol)+'/analysis?'+query,'POST',undefined,210000);
      if(id===generation&&stamp===JSON.stringify(reading))aiReading.show(answer,{title,context,answer:data});
      document.dispatchEvent(new Event('trenddesk-ai-usage'));
    }catch(e){if(id===generation&&stamp===JSON.stringify(reading))aiReading.show(answer,{title,context,error:e.message})}
    finally{if(id===generation){analyzing=false;button.disabled=!reading?.readings.length}}
  };
})();
