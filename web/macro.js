'use strict';
(() => {
  let loading=false;
  let checked=null, pane='all', pending='', received=0;
  const answers={}, problems={};
  let bottomReady=false;
  function syncAnalyzeButton(){
    $('macro-analyze').disabled=Boolean(pending)||(pane==='bottom'&&!bottomReady);
  }
  function showAnswerStatus(){
    const answer=answers[pane];
    const title={all:'美股宏观环境',bubble:'AI 泡沫指数',bottom:'美股市场见底'}[pane];
    const active=answer||pending===pane||problems[pane];
    aiReading.show('macro-ai-output',active?{title,answer,context:answer?'数据截至 '+aiReading.stamp(answer.as_of):'',
      pending:pending===pane?'正在解读…':'',error:problems[pane],note:answer&&checked>answer.as_of?'数据已重新检查，可再次分析。':''}:null);
    $('macro-ai-status').textContent=active?'':pane==='bottom'?'结合市场走势和经济环境，看看大盘有没有站稳。':pane==='bubble'?'结合市场环境，看看本期泡沫风险主要来自哪里。':'结合市场走势、经济数据和政策消息解读。';
  }
  const pctChange=m=>m.change===0?'持平':(m.change>0?'上升 ':'下降 ')+number(Math.abs(m.change),2)+(m.code==='VIXCLS'?' 点':' 个百分点');
  const signed=(v,d=1)=>(v>0?'+':'')+number(v,d);
  function explainBubble(m){
    const d=m.detail;
    if(!d)return '<p class="muted small">当期七项明细暂未取得，可通过当日原文核对总分。</p>';
    const axes=d.axes.map(a=>'<div><b>'+esc(a.name)+' · '+number(a.value,1)+' · '+gradeBadge(bubbleGrade(a.band,m.stale))+'</b><p>'+
      esc(a.meaning)+'</p>'+(a.rank!=null&&a.since?'<small>'+esc(a.since.slice(0,4))+' 年以来第 '+number(a.rank,0)+' 百分位</small>':'')+'</div>').join('');
    const drivers=d.pillars.filter(p=>p.contribution!=null).sort((a,b)=>Math.abs(b.contribution)-Math.abs(a.contribution));
    const moves=drivers.slice(0,3).map(p=>esc(p.name)+' '+signed(p.contribution,2)+' 分').join('，');
    const rows=d.pillars.map(p=>'<tr><th scope="row">'+esc(p.name)+'</th><td>'+number(p.weight,0)+(p.weight==null?'':'%')+'</td><td>'+
      number(p.value,1)+'</td><td>'+esc(p.meaning)+'</td></tr>').join('');
    const obs=d.evidence.map(e=>'<li><span>'+esc(e.label)+'</span> <b>'+number(e.value,Number.isInteger(e.value)?0:2)+' '+esc(e.unit)+
      '</b> <small class="muted">'+esc(e.date)+'</small></li>').join('');
    const levels=d.pillars.filter(p=>p.value!=null).sort((a,b)=>b.value-a.value);
    let contrast='';
    if(levels.length>1){
      const highest=levels[0],lowest=levels.at(-1);
      contrast='<p>分项读数范围从'+esc(lowest.name)+'的 '+number(lowest.value,1)+' 分，到'+esc(highest.name)+'的 '+number(highest.value,1)+' 分。</p>';
    }
    return (m.detail_unavailable?'<p class="muted small">分项刷新失败，以下为同一观测日的已保存明细。</p>':'')+
      '<p class="bubble-summary">'+esc(d.summary)+'</p><div class="bubble-axes">'+axes+'</div>'+
      '<h4>总分由哪些因素构成？</h4>'+contrast+(moves?'<p>较上期，发布方列出的主要贡献为'+moves+'。正值推高总分，负值拉低总分。</p>':'')+
      '<details><summary>查看七项分数、权重和含义</summary><div class="bubble-table"><table><thead><tr><th>因素</th><th>权重</th><th>分数</th><th>衡量的问题</th></tr></thead><tbody>'+rows+'</tbody></table></div></details>'+
      (obs?'<details><summary>查看底层观测与数据日期（'+d.evidence.length+' 项）</summary><ul>'+obs+'</ul></details>':'')+
      '<p class="muted small">发布方的历史回放用于辨识过热环境。要把它用作交易条件，还需验证高分后不同持有期的回撤和误报率。<a href="https://aibubblemonitor.com/v2/backtest" target="_blank" rel="noreferrer">查看验证范围 ↗</a></p>';
  }
  function renderBubble(m){
    const host=$('bubble-reading');
    if(!m){host.textContent='暂无可用读数，可点击「刷新数据」重试。';return;}
    const history=m.history||[];
    const change=m.change==null?'':m.change===0?'较上期持平':'较上期'+(m.change>0?'上升 ':'下降 ')+number(Math.abs(m.change),1)+' 分';
    const components=Object.entries(m.components).map(([name,value])=>
      '<span>'+esc(name)+' <b>'+number(value,1)+'</b></span>').join('');
    let chart='';
    if(history.length>1){
      const scores=history.map(p=>p.value), low=Math.max(0,Math.floor(Math.min(...scores))-1), high=Math.min(100,Math.ceil(Math.max(...scores))+1);
      const xs=i=>32+282*i/(history.length-1), ys=v=>5+47*(high-v)/(high-low);
      const path=history.map((p,i)=>xs(i)+','+ys(p.value)).join(' ');
      const dots=history.map((p,i)=>'<circle cx="'+xs(i)+'" cy="'+ys(p.value)+'" r="4" fill="transparent"><title>'+esc(p.date)+' · '+number(p.value,1)+' 分</title></circle>').join('');
      chart='<figure><figcaption>最近 '+history.length+' 期 · '+esc(history[0].date)+' 至 '+esc(m.date)+'</figcaption>'+
        '<svg viewBox="0 0 320 58" role="img" aria-label="AI 泡沫指数近期走势"><text x="2" y="11">'+high+'</text><text x="2" y="54">'+low+'</text>'+
        '<polyline fill="none" stroke="currentColor" stroke-width="2" points="'+path+'"/>'+dots+'</svg></figure>';
    }
    const rank=m.detail?.rank, since=m.detail?.since;
    const trend=[5,20].filter(n=>history.length>n).map(n=>n+' 期 '+signed(m.value-history.at(-1-n).value)+' 分').join(' · ');
    host.innerHTML='<div class="bubble-layout"><div><strong>'+number(m.value,1)+' <small>/ 100 · '+gradeBadge(bubbleGrade(m.band,m.stale))+'</small></strong>'+
      (rank!=null&&since?'<p>'+esc(since.slice(0,4))+' 年以来第 '+number(rank,0)+' 百分位</p>':'')+
      '<p>'+esc([change,trend].filter(Boolean).join(' · '))+'</p><a class="text-button" href="'+esc(m.source)+'" target="_blank" rel="noreferrer">'+esc(m.provider)+' · '+esc(m.date)+' ↗</a>'+
      (m.detail?.reconstructed?'<small> 历史重建</small>':'')+
      (m.stale?'<p class="data-warning">缓存或发布滞后，AI 解读暂不引用该读数。</p>':'')+'</div>'+chart+'</div>'+
      (!m.detail?.axes.length?'<div class="bubble-components">'+components+'</div>':'')+explainBubble(m);
  }
  function renderBottom(reading){
    const host=$('bottom-reading'),setup=reading?.setup;
    bottomReady=Boolean(setup);
    syncAnalyzeButton();
    if(!setup){
      host.textContent=(reading?.note||'暂无价格数据。')+(reading?.date?' 最近可用日线 '+reading.date+'。':'');
      return;
    }
    const score=reading.score!=null?reading.score+' / 100 分':reading.score_range?'可能得分 '+reading.score_range.join('–')+' / 100':'未启动评分';
    const cards=reading.factors.map(f=>{
      const source=f.url?'<a href="'+esc(f.url)+'" target="_blank" rel="noreferrer">'+esc(f.source)+' ↗</a>':esc(f.source);
      const status=f.passed==null?'待补充':f.passed?'已满足':'未满足';
      return '<div><strong>'+esc(f.title)+'</strong> '+gradeBadge(grade(f.passed===true?1:0,status,f.rule))+
        '<p>'+esc(f.value)+'</p><p>'+esc(f.rule)+'</p><small>'+ (setup.active?(f.points??'—')+' / 20 分 · ':'')+
        esc(f.date||'无观测日期')+' · '+source+'</small></div>';
    }).join('');
    host.innerHTML='<h3>'+gradeBadge(grade(reading.grade,reading.stage,reading.note))+' '+esc(score)+'</h3>'+
      '<p>SPY 收盘 <b>'+number(setup.close)+'</b>（'+esc(reading.date)+'） · 从 '+esc(setup.peak_date)+' 的 '+number(setup.peak)+
      ' 到 '+esc(setup.low_date)+' 的 '+number(setup.low)+'，回撤 <b>'+number(setup.drawdown,2)+'%</b>。</p>'+
      '<div class="bubble-axes">'+cards+'</div><p>'+esc(reading.note)+'</p>'+
      '<details><summary>评分方法与数据范围</summary><p>'+esc(reading.method)+'</p></details>';
  }
  function render(data) {
    checked=data.checked;
    showAnswerStatus();
    $('macro-status').textContent='公开市场数据 · 最近检查 '+timeText(data.checked)+' ET'+
      (data.unavailable.length?' · 获取失败：'+data.unavailable.join('、')+'。已有记录会标记为缓存。':' · 各指标按来源发布频率更新');
    $('macro-sentiment').textContent=data.sentiment;
    const bubble=data.indicators.find(m=>m.code==='AIBI');
    renderBubble(bubble);
    renderBottom(data.bottom);
    $('bubble-shortcut').textContent=bubble?'AI 泡沫指数 · '+number(bubble.value,1)+' / 100 · '+bubble.band+' · '+bubble.date+(bubble.stale?' · 缓存或滞后':'')+' ↗':'查看 AI 泡沫指数 ↗';
    if(bubble)$('bubble-shortcut').dataset.grade=bubbleGrade(bubble.band,bubble.stale).level;
    else $('bubble-shortcut').removeAttribute('data-grade');
    const ranked=data.indicators.filter(m=>m.code!=='AIBI').sort((a,b)=>Number(b.percentile!=null)-Number(a.percentile!=null));
    $('macro-cards').innerHTML=ranked.map(m=>{
      const monthly=['CPIAUCSL','UNRATE'].includes(m.code);
      const date=monthly?m.date.slice(0,7):m.date;
      return `<article><a href="${esc(m.source)}" target="_blank" rel="noreferrer">${esc(m.title)} ↗</a>${gradeBadge(macroGrade(m))}<strong>${number(m.value)}<small> ${esc(m.unit)}</small></strong><div>较上期${pctChange(m)}</div>${m.percentile!=null?`<div>过去一年 · 第 ${number(m.percentile,1)} 百分位</div>`:''}<small class="muted">${esc(date)} · ${esc(m.provider||'FRED')}${m.stale?' · 缓存或观测滞后':''}</small>${m.note?`<div>${esc(m.note)}</div>`:''}</article>`;
    }).join('')||'<p class="muted">暂无宏观观测，请稍后刷新。</p>';
  }
  let difficultyBusy=false, difficultyChecked=0, difficultyRetry;
  async function loadDifficulty(manual=false){
    if(difficultyBusy||(!manual&&Date.now()-difficultyChecked<900000))return;
    difficultyBusy=true;
    clearTimeout(difficultyRetry);
    try{
      const data=await request('/api/macro/difficulty?refresh='+manual,'GET',undefined,35000);
      const status=data.date?'截至 '+data.date+' 美股收盘':'等待首批收盘数据';
      $('difficulty-date').textContent=[status,data.stale?'应更新至 '+data.expected:null,
        data.busy?'正在同步':data.error||null,'高分表示做多更难'].filter(Boolean).join(' · ');
      $('difficulty-cards').innerHTML=data.periods.map(p=>{
        const heading='<h4>'+esc(p.period)+'</h4>';
        if(p.score==null)return '<article>'+heading+'<p>'+esc(p.reason)+'</p></article>';
        const rank=p.percentile;
        const band=rank>=90?[-3,'很难']:rank>=70?[-2,'偏难']:rank<=10?[3,'很容易']:rank<=30?[2,'较易']:[0,'常态'];
        return '<article>'+heading+'<div class="difficulty-score"><strong>'+number(p.score,1)+'</strong><small>/ 100</small> '+
          gradeBadge(grade(band[0],band[1],'难度按综合分历史百分位分级'))+'</div>'+
          '<b>历史第 '+number(rank,1)+' 百分位</b><p class="muted small">'+p.sessions+' 个交易日 · '+p.samples+' 个可比时期</p>'+
          '<details><summary>查看依据</summary>'+p.factors.map(f=>'<p>'+esc(f.label)+' '+number(f.value,2)+esc(f.unit)+
            ' · 第 '+number(f.percentile,1)+' 百分位 · 权重 '+f.weight+'%</p>').join('')+
          '<p>样本起始日范围 '+esc(p.history_start)+' 至 '+esc(p.history_end)+'</p></details></article>';
      }).join('');
      if(data.busy){
        difficultyChecked=0;
        difficultyRetry=setTimeout(()=>{if(pane==='all'&&!$('macro-section').hidden)loadDifficulty()},12000);
      }else difficultyChecked=Date.now();
    }catch(e){
      $('difficulty-date').textContent='本次读取失败 · '+e.message;
    }finally{difficultyBusy=false}
  }
  let calendarBusy=false, calendarChecked=0;
  async function loadCalendar(manual=false){
    if(calendarBusy||(!manual&&Date.now()-calendarChecked<900000))return;
    calendarBusy=true;
    try{
      const data=await request('/api/macro/calendar?refresh='+manual,'GET',undefined,25000);
      const groups=new Map();
      for(const e of data.events){
        const day=e.at.slice(0,10);if(!groups.has(day))groups.set(day,[]);
        groups.get(day).push(e);
      }
      $('calendar-list').innerHTML=[...groups].map(([day,events])=>`<div class="release-day"><strong>${esc(day)}</strong><div>`+
        events.map(e=>`<p><span class="importance" data-impact="${esc(e.importance)}" title="工作台按数据类型分级，表示事件关注优先度">${esc(e.importance)}</span> <time>${esc(e.at.slice(11,16))}</time> <a href="${esc(e.url)}" title="${esc(e.detail)}" target="_blank" rel="noreferrer">${esc(e.title)} ↗</a> <small>${esc(e.source)}${e.cached?' · 缓存 '+esc(e.updated.slice(0,10)):''}</small></p>`).join('')+'</div></div>').join('')||'此窗口暂无已取得的官方日程。';
      if(data.errors.length)$('calendar-list').insertAdjacentHTML('beforeend','<p class="muted small">'+esc(data.errors.join('、'))+' 日程暂未刷新，请以官方最新安排为准。</p>');
      calendarChecked=Date.now();
    }catch(e){$('calendar-list').textContent='日历暂不可用 · '+e.message}
    finally{calendarBusy=false}
  }
  async function refresh(manual=false) {
    if(pane==='all'){loadDifficulty(manual);loadCalendar(manual);if(manual){window.refreshHeadlines();window.loadSentiment(true)}}
    if(loading) return;
    loading=true;$('macro-refresh').disabled=true;
    try {
      render(await request(manual?'/api/macro/refresh':'/api/macro',manual?'POST':'GET',undefined,35000));
      received=Date.now();
    } catch(e) {$('macro-status').textContent='宏观环境更新失败 · '+e.message;}
    finally {loading=false;$('macro-refresh').disabled=false;}
  }
  $('macro-refresh').onclick=()=>refresh(true);
  async function analyze(focus){
    const button=$('macro-analyze'), profile=$('macro-profile');
    if(button.disabled)return;
    button.disabled=true;
    $('bubble-analyze').disabled=true;
    profile.disabled=true;
    pending=focus;
    delete answers[focus];
    delete problems[focus];
    showAnswerStatus();
    try {
      answers[focus]=await request('/api/macro/analysis?focus='+focus+'&profile='+profile.value,'POST',undefined,210000);
      document.dispatchEvent(new Event('trenddesk-ai-usage'));
    } catch(e){
      problems[focus]='解读失败 · '+e.message;
    } finally {
      $('bubble-analyze').disabled=false;
      profile.disabled=false;
      pending='';
      syncAnalyzeButton();
      showAnswerStatus();
    }
  }
  $('macro-analyze').onclick=()=>analyze(pane);
  $('bubble-analyze').onclick=()=>analyze('bubble');
  window.openMacro=(focus='all')=>{
    pane=focus;if(focus==='all'){loadDifficulty();loadCalendar();window.refreshHeadlines()}
    for(const el of document.querySelectorAll('[data-macro-pane]'))el.hidden=el.dataset.macroPane!==focus;
    $('macro-heading').textContent=focus==='bottom'?'美股市场见底分析':focus==='bubble'?'当期指数':'美股宏观环境';
    $('macro-ai-heading').textContent=focus==='bottom'?'筑底证据 AI 解读':focus==='bubble'?'指数 AI 解读':'宏观 AI 解读';
    $('macro-analyze').textContent=focus==='bottom'?'AI 分析市场见底信号':'分析宏观环境';
    syncAnalyzeButton();
    $('macro-analyze').hidden=focus==='bubble';
    $('bubble-analyze').hidden=focus!=='bubble';
    showAnswerStatus();
    if(Date.now()-received>=900000)refresh();
  };
  setInterval(()=>{if(!document.hidden&&!$('macro-section').hidden)refresh();},900000);
})();
