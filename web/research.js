'use strict';
(() => {
  const labels = {breakout:'顺势突破', pullback:'回调转强', near:'接近突破位'};
  let rule='顺势突破', config=null, pending=false, lastAuto='', result=null, problem='';
  let lastSelection='', adviceContext='', adviceGeneration=0;
  let deepResult=null;
  let catalogVersion=0;
  const effortNames={default:'模型默认',none:'关闭推理',minimal:'最低',low:'低',medium:'中',high:'高',xhigh:'极高',max:'最高'};
  function profileEditor(id, choice) {
    const models=config.model_efforts;
    const picker=$(id+'-select'), custom=$(id), strength=$(id+'-effort');
    const catalog=config.catalog?.models||[];
    picker.replaceChildren();
    function group(label,ids){
      if(!ids.length)return;
      const g=document.createElement('optgroup');g.label=label;
      for(const model of ids)g.append(new Option(model,model));
      picker.append(g);
    }
    group('账户可用 · 内置模型',Object.keys(models).filter(m=>catalog.includes(m)));
    group('内置模型 · 可用性取决于账户',Object.keys(models).filter(m=>!catalog.includes(m)));
    group('账户清单 · 其他模型与快照',catalog.filter(m=>!Object.hasOwn(models,m)));
    picker.add(new Option('自定义模型…','custom'));
    picker.value=catalog.includes(choice.model)||Object.hasOwn(models,choice.model)?choice.model:'custom';
    custom.value=picker.value==='custom'?choice.model:'';
    function update(effort) {
      const isCustom=picker.value==='custom';
      custom.parentElement.hidden=!isCustom;
      custom.required=isCustom;
      const base=(isCustom?custom.value.trim():picker.value).replace(/-\d{4}-\d{2}-\d{2}$/,'');
      const known=Object.hasOwn(models,base);
      const levels=known?models[base]:base?(config.custom_efforts||[]):[];
      strength.replaceChildren(...['default',...levels].map(level=>new Option(effortNames[level],level)));
      if(known&&!levels.length)strength.options[0].text='该模型不支持调整';
      if(base&&!known)for(const opt of [...strength.options].slice(1))opt.text+='（兼容性待验证）';
      strength.value=levels.includes(effort)?effort:'default';
      strength.disabled=!levels.length;
    }
    picker.onchange=()=>update(strength.value);
    custom.oninput=()=>update(strength.value);
    update(choice.effort);
  }
  function readChoice(id) {
    const picker=$(id+'-select').value;
    return {model:picker==='custom'?$(id).value.trim():picker, effort:$(id+'-effort').value};
  }
  function describe(choice) {
    return choice.model+'（'+effortNames[choice.effort]+'）';
  }
  const count=v=>v==null?'未返回':Number(v).toLocaleString('zh-CN');
  async function loadUsage() {
    try {
      const u=await request('/api/ai/usage');
      $('ai-totals').textContent=`本机累计（从启用统计起） · ${count(u.calls||0)} 次有用量回报的调用\n输入 ${count(u.input_tokens||0)} · 输出 ${count(u.output_tokens||0)} · 合计 ${count(u.total_tokens||0)} tokens`;
      const l=u.latest;
      $('ai-limits').textContent=l?`最近响应 · ${l.model} · ${timeText(l.time)} ET\n请求剩余 / 上限：${l.remaining_requests??'未返回'} / ${l.limit_requests??'未返回'}，当时距重置 ${l.reset_requests??'未知'}\nToken 剩余 / 上限：${l.remaining_tokens??'未返回'} / ${l.limit_tokens??'未返回'}，当时距重置 ${l.reset_tokens??'未知'}`:'收到模型响应后显示该模型的限流窗口快照。';
    } catch(e) {$('ai-totals').textContent=e.message;}
  }
  $('ai-usage').ontoggle=()=>{if($('ai-usage').open)void loadUsage();};
  document.addEventListener('trenddesk-ai-usage',()=>{if($('ai-usage').open)void loadUsage();});
  function showCatalog(){
    const cache=config?.catalog;
    $('ai-model-list').textContent=cache?.models.join('\n')||'';
    $('ai-catalog-info').textContent=cache?'已缓存 '+cache.models.length+' 个账户模型 · '+new Date(cache.updated_at).toLocaleString('zh-CN')+' 更新':
      '可直接选择内置模型。手动刷新可将当前 Key 的完整清单保存在本机。';
    $('ai-list-models').disabled=!config?.configured;
  }
  async function loadCatalog() {
    const version=++catalogVersion;
    const info=$('ai-catalog-info');
    if(!config?.configured){info.textContent='请先保存 API Key，然后刷新清单。';return;}
    info.textContent='正在读取当前 Key 的模型…';
    $('ai-list-models').disabled=true;
    try {
      const data=await request('/api/ai/models','POST');
      if(version!==catalogVersion)return;
      config.catalog=data;
      for(const id of ['ai-model','ai-deep-model'])profileEditor(id,readChoice(id));
      showCatalog();
    } catch(e){if(version===catalogVersion){showCatalog();info.textContent+=' · 刷新失败：'+e.message}}
    finally{if(version===catalogVersion)$('ai-list-models').disabled=!config?.configured}
  }
  $('ai-list-models').onclick=loadCatalog;
  function facts(analysis, name) {
    return analysis.conditions.filter(c=>c.group==='共同条件' || c.group===name ||
      (name!=='接近突破位' && c.group==='入场量能'));
  }
  function rows(conditions, interactive=false) {
    return conditions.map(c=>`<div class="research-row"><strong class="${c.met?'positive':'muted'}">${c.met?'✓ 满足':'· 未满足'}</strong><div><b>${esc(c.label)}</b><small>${esc(c.evidence)}</small>${interactive?`<button class="text-button" data-condition="${esc(c.label)}" data-group="${esc(c.group)}">AI 解读</button>`:''}</div></div>`).join('');
  }
  let conditionSeq=0,conditionContext='';
  $('research-checks').addEventListener('click',async e=>{
    const b=e.target.closest('[data-condition]'), a=current()?.analysis;
    if(!b||!stateReachable||mode!=='live'||current()?.entry_score?.paused||!a?.bar_close_time)return;
    const seq=++conditionSeq, ticker=selected, stamp=a.bar_close_time;
    const query=new URLSearchParams({label:b.dataset.condition,group:b.dataset.group,as_of:stamp,profile:$('condition-profile').value});
    const output=$('condition-answer');
    const title=ticker+' · '+b.dataset.condition,context='15 分钟收盘 · '+aiReading.stamp(stamp);
    aiReading.show(output,{title,context,pending:'正在解读该项条件…'});
    try{
      const ans=await request('/api/ai/condition/'+encodeURIComponent(ticker)+'?'+query,'POST',undefined,205000);
      if(seq===conditionSeq && selected===ticker && mode==='live')aiReading.show(output,{title,context,answer:ans});
      document.dispatchEvent(new Event('trenddesk-ai-usage'));
    }catch(error){if(seq===conditionSeq && selected===ticker)aiReading.show(output,{title,context,error:error.message});}
  });
  window.conditionEvidence = e => {
    if(!labels[e.kind] || !e.payload?.conditions?.some(c=>c.group)) return '';
    return '<h4>提醒触发时的指标</h4>'+rows(facts(e.payload,labels[e.kind]));
  };
  function draw() {
    const item=current(), a=item?.analysis, live=mode==='live';
    const selection=mode+'/'+selected;
    if(selection!==lastSelection) {
      lastSelection=selection; result=null; deepResult=null; problem=''; lastAuto=''; $('ai-auto').checked=false;
      if(a?.signals?.length) rule=labels[a.signals[0].kind]||rule;
    }
    $('research-symbol').textContent=selected+' · 短线信号条件';
    $('research-time').textContent=a?.bar_close_time?'15 分钟收盘 '+timeText(a.bar_close_time)+' ET':'等待已收盘 K 线';
    const active=a?.signals?.map(s=>s.title)||[];
    const context=!stateReachable?'后台离线':!live?'演示行情':!state?.connected?'行情已断开':!state.market.open&&!state.market.close_confirmation?'收盘复盘':
      !item?.synced||!a?.fresh?'行情同步中':!item?.quote_fresh?'报价已过期':'常规时段监控';
    $('research-context').textContent=context+' · '+(live&&(!stateReachable||item?.entry_score?.paused)?'暂停盘中解读':active.length?'本根满足 '+active.join('、'):'本根暂无完整信号');
    const selectedFacts=a?facts(a,rule):[];
    document.querySelectorAll('#research-tabs button').forEach(b=>b.classList.toggle('active',b.dataset.rule===rule));
    const marketOpen=state?.market.open||state?.market.close_confirmation;
    const eligible=Boolean(stateReachable && live && item?.entry_score && !item.entry_score.paused && a?.ready && a.fresh);
    const nextContext=selection+'/'+eligible+'/'+Boolean(marketOpen)+'/'+$('extended-enabled').checked;
    if(nextContext!==adviceContext){
      adviceContext=nextContext;adviceGeneration++;
      pending=false;result=null;deepResult=null;problem='';
    }
    const conditionKey=[nextContext,rule,a?.bar_close_time].join('/');
    if(conditionContext!==conditionKey){
      conditionContext=conditionKey;conditionSeq++;aiReading.show('condition-answer',null);
    }
    $('research-checks').innerHTML=selectedFacts.length?rows(selectedFacts,eligible):'<p class="muted">等待可评估的历史数据。</p>';
    $('ai-request').disabled=!config?.configured || !eligible || pending;
    $('ai-deep').disabled=$('ai-request').disabled;
    $('ai-auto').disabled=!live || !config?.configured;
    $('ai-settings').disabled=!live || pending || !config;
    $('research-ai-settings').disabled=$('ai-settings').disabled;
    $('ai-status').textContent=!live?'演示模式':config?
      '盘中 '+describe(config.profiles.routine)+' · 深入 '+describe(config.profiles.deep)+(config.configured?'':' · 请在「AI 接入」填写密钥。'):'正在读取配置…';
    $('ai-request').textContent=pending==='routine'?'正在解读…':'盘中快速解读';
    $('ai-deep').textContent=pending==='deep'?'正在深入分析…':'深入分析当前股票';
    for(const [profile,previous,host,label] of [['routine',result,'ai-output','盘中快速解读'],['deep',deepResult,'ai-deep-output','单股深入分析']]){
      const answer=live&&previous?.symbol===selected?previous:null;
      const error=problem?.profile===profile?problem.message:'',waiting=pending===profile;
      const context=answer?[answer.session,'K 线收盘 '+aiReading.stamp(answer.bar_close_time),
        answer.quote?'报价 '+number(answer.quote.price)+' · '+aiReading.stamp(answer.quote.time):''].filter(Boolean).join(' · '):'';
      const notes=[answer&&(waiting||error)?'下方保留上次结果。':'',answer&&answer.bar_close_time!==a?.bar_close_time?'已有更新 K 线。':''];
      aiReading.show(host,answer||error||waiting?{title:selected+' · '+label,context,answer,error,pending:waiting?'正在生成解读…':'',note:notes.join('')}:null);
    }
    const token=selection+'/'+a?.bar_close_time;
    const age=Date.parse(state?.now)-Date.parse(a?.bar_close_time);
    if(eligible && marketOpen && age>=0 && age<=120000 && config?.configured && $('ai-auto').checked && !pending && lastAuto!==token) {
      lastAuto=token; void getAdvice();
    }
  }
  async function getAdvice(profile='routine') {
    if(pending || !stateReachable || mode!=='live' || !current()?.entry_score || current().entry_score.paused) return;
    const ticker=selected,generation=adviceGeneration;
    pending=profile; problem=''; draw();
    try {
      const response=await fetch('/api/ai/advice/'+encodeURIComponent(ticker)+'?profile='+profile+'&extended_hours='+String($('extended-enabled').checked),{method:'POST',headers:{'X-TrendDesk':'local'},signal:AbortSignal.timeout(195000)});
      const data=await response.json();
      if(!response.ok) throw new Error(data.detail || '请求失败');
      if(generation===adviceGeneration && selected===ticker && mode==='live') {
        if(profile==='deep') deepResult=data;
        else result=data;
      }
    } catch(e) {
      if(generation===adviceGeneration && selected===ticker && mode==='live') problem={profile,message:e.message};
    } finally {if(generation===adviceGeneration){pending=false;draw()}if($('ai-usage').open)void loadUsage();}
  }
  document.querySelectorAll('#research-tabs button').forEach(b=>b.onclick=()=>{rule=b.dataset.rule;draw();});
  $('ai-request').onclick=()=>getAdvice('routine');
  $('ai-deep').onclick=()=>getAdvice('deep');
  $('ai-auto').onchange=draw;
  $('ai-settings').onclick=async()=>{
    try{config=await request('/api/ai/config')}catch(e){toast(e.message);return}
    if(!config.key_storage){
      toast('当前会话仍为旧版。请先运行项目中的 Save-API-Key.cmd，完成加密保存后刷新页面。');
      return;
    }
    $('ai-key-state').textContent=({
      dpapi:'当前密钥已加密保存。',environment:'当前使用环境变量中的密钥。',
      unreadable:'当前 Windows 用户未能解密原密钥，请重新输入。',empty:'尚未保存密钥。'
    })[config.key_storage]||'';
    profileEditor('ai-model',config.profiles.routine);
    profileEditor('ai-deep-model',config.profiles.deep);
    showCatalog();
    $('ai-key').value='';$('ai-dialog').showModal();
  };
  $('ai-dialog').addEventListener('close',()=>{$('ai-key').value='';});
  $('research-ai-settings').onclick=()=>$('ai-settings').click();
  async function save(clear) {
    const payload={...readChoice('ai-model'),deep:readChoice('ai-deep-model')};
    if(clear || $('ai-key').value.trim()) payload.key=clear?'':$('ai-key').value.trim();
    try {
      config=await request('/api/ai/config','PUT',payload);
      catalogVersion++;$('ai-catalog').open=false;showCatalog();
      result=null;deepResult=null;problem='';if(!config.configured) $('ai-auto').checked=false;
      $('ai-dialog').close();draw();
      if(clear) toast('已清除本机密钥');
      else toast('已保存：盘中 '+describe(config.profiles.routine)+' · 深入 '+describe(config.profiles.deep));
    } catch(e) { toast(e.message); }
  }
  $('ai-form').onsubmit=e=>{e.preventDefault();void save(false);};
  $('ai-clear').onclick=()=>save(true);
  window.renderResearch=draw;
  request('/api/ai/config').then(value=>{config=value;draw();}).catch(e=>{problem={profile:'routine',message:e.message};draw();});
})();
