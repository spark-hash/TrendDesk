'use strict';
function newsBriefHtml(answer){
  const brief=answer.brief, levels={'偏多':2,'偏空':-2,'中性':0}, numbers=new Map();
  function references(key){
    return brief.sources[key].filter(s=>/^https?:\/\//i.test(s.url)).map(s=>{
      if(!numbers.has(s.url))numbers.set(s.url,numbers.size+1);
      return ' <a class="news-cite" href="'+esc(s.url)+'" target="_blank" rel="noreferrer" title="'+esc(s.title)+'" aria-label="来源：'+esc(s.title)+'">['+numbers.get(s.url)+']</a>';
    }).join('');
  }
  const card='<div class="news-brief"><header>'+gradeBadge(grade(levels[brief.direction], 'AI '+brief.direction,brief.reason))+
    '<strong>'+esc(brief.target)+'</strong></header><p><b>事件</b> '+esc(brief.summary)+references('summary')+'</p><p><b>理由</b> '+
    esc(brief.reason)+references('reason')+'</p>';
  const other=references('other');
  const basis=answer.evidence==='excerpt_after_search'?'<small>仅据快讯原文 · 联网未取得可核查的引用</small>':'';
  return card+basis+(other?'<small>来源'+other+'</small>':'')+'</div>';
}
(() => {
  const field = $('fj-text'), submit = $('fj-submit'), profile = $('fj-profile');
  const status = $('fj-status'), result = $('fj-result'), frame = $('fj-frame');
  const translate=$('fj-translate'),research=$('fj-research');
  const install=$('fj-install'),openFolder=$('fj-open-extension'),folderStatus=$('fj-folder-status'),pathField=$('fj-folder-path');
  openFolder.onclick=async()=>{
    install.open=true;openFolder.disabled=true;
    folderStatus.textContent='正在打开扩展文件夹…';
    pathField.parentElement.hidden=true;
    try{
      const data=await request('/api/financialjuice/open-extension-folder','POST');
      pathField.value=data.path;pathField.parentElement.hidden=false;
      folderStatus.textContent=data.opened?'已请求打开文件夹。加载扩展时也可粘贴以下路径。':'请复制以下路径，在浏览器的文件夹选择窗口中粘贴。';
    }catch(e){folderStatus.textContent=e.message}
    finally{openFolder.disabled=false}
  };
  $('fj-copy-folder').onclick=async()=>{
    try{await navigator.clipboard.writeText(pathField.value);folderStatus.textContent='已复制扩展文件夹路径。'}
    catch{pathField.focus();pathField.select();folderStatus.textContent='路径已选中，请按 Ctrl+C 复制。'}
  };
  const extensionState=$('fj-extension-state'),feedOrigin='https://feed.financialjuice.com';
  const toggle=$('fj-bulk'),bulkStatus=$('fj-bulk-status'),retry=$('fj-bulk-retry'),translations=new Map();
  let modern=false,enabled=localStorage.getItem('td-fj-translate')==='on',texts=[],pendingBatch=null,batchTimer,problem='',rowBusy=false;
  function post(type,data){frame.contentWindow?.postMessage({type,...data},feedOrigin)}
  function controls(){
    toggle.disabled=!modern;toggle.setAttribute('aria-pressed',String(enabled&&modern));
    retry.hidden=!enabled||!problem;
    const count=texts.filter(t=>translations.has(t)).length;
    bulkStatus.textContent=!enabled||!modern?'':problem||(!texts.length?'等候快讯条目…':`已翻译 ${count} / ${texts.length} 段 · GPT-6 Luna`);
    if(modern)post('td-fj-options',{enabled,busy:rowBusy||field.disabled});
  }
  function deliver(){
    if(enabled&&modern)post('td-fj-translations',{pairs:texts.filter(t=>translations.has(t)).map(t=>[t,translations.get(t)])});
  }
  function schedule(delay=180){
    clearTimeout(batchTimer);
    if(!modern||!enabled||problem||rowBusy||field.disabled||pendingBatch||document.hidden||$('financialjuice').hidden)return;
    batchTimer=setTimeout(batch,delay);
  }
  async function batch(){
    if(!enabled||rowBusy||field.disabled||pendingBatch||document.hidden||$('financialjuice').hidden)return;
    const titles=[];let length=0;
    for(const t of texts){
      if(translations.has(t))continue;
      if(titles.length>=12||length+t.length>4500)break;
      length+=t.length;titles.push(t);
    }
    if(!titles.length)return;
    let delay=100;
    pendingBatch=request('/api/news/translate-headlines','POST',{titles},200000);
    try{
      const data=await pendingBatch;
      for(const t of titles){
        if(!data.translations[t])throw new Error('部分译文缺失');
        translations.set(t,data.translations[t]);
      }
      if(!data.cached)document.dispatchEvent(new Event('trenddesk-ai-usage'));
      deliver();
    }catch(e){
      if(e.message.includes('已有 AI 请求'))delay=4000;
      else problem='翻译已暂停 · '+e.message;
    }finally{pendingBatch=null;controls();schedule(delay)}
  }
  toggle.onclick=()=>{
    enabled=!enabled;localStorage.setItem('td-fj-translate',enabled?'on':'off');
    problem='';controls();deliver();schedule();
  };
  retry.onclick=()=>{problem='';controls();schedule()};
  document.addEventListener('visibilitychange',()=>schedule());
  window.addEventListener('hashchange',()=>schedule());
  window.addEventListener('message',async event=>{
    if(event.source!==window||event.origin!==location.origin)return;
    if(event.data?.type==='td-fj-installed'){
      if(!installed){
        markInstalled();
        extensionState.textContent='扩展已安装 · 等待快讯组件连接。';
      }
      return;
    }
    if(event.data?.type!=='td-fj-items')return;
    const m=event.data.message;
    if(m?.action==='ready'){
      modern=true;connected();controls();return;
    }
    if(m?.action==='items'&&Array.isArray(m.texts)&&enabled){
      texts=[...new Set(m.texts.filter(t=>typeof t==='string'&&t.trim()&&t.length<=1200))];
      deliver();controls();schedule();return;
    }
    if(m?.action==='analyze'&&!$('financialjuice').hidden&&!field.disabled&&!rowBusy&&typeof m.text==='string'&&m.text.trim()){
      rowBusy=true;controls();
      field.value=m.text.slice(0,1200);updateDraft();
      field.disabled=profile.disabled=translate.disabled=submit.disabled=research.disabled=true;
      status.textContent=pendingBatch?'本批翻译完成后立即分析这条快讯…':'正在准备联网分析…';
      $('fj-form').scrollIntoView({block:'nearest'});
      try{
        if(pendingBatch)await pendingBatch.catch(()=>{});
        await runForm(false,true,m.url);
      }finally{rowBusy=false;controls();schedule()}
    }
  });
  let installed=false,probeTimer;
  function markInstalled(){
    installed=true;
    clearTimeout(probeTimer);
    openFolder.hidden=install.hidden=true;
    install.open=false;
  }
  function probe(){
    if(location.hash!=='#financialjuice'||installed)return;
    window.postMessage({type:'td-fj-check-install'},location.origin);
    clearTimeout(probeTimer);
    probeTimer=setTimeout(()=>{
      openFolder.hidden=install.hidden=false;
      extensionState.textContent='尚未检测到扩展 · 可展开安装步骤。';
    },3500);
  }
  window.addEventListener('hashchange',probe);
  probe();
  frame.addEventListener('load',()=>{
    if(!frame.hasAttribute('src'))return;
    frame.contentWindow.postMessage({type:'trenddesk-extension-ping'},feedOrigin);
  });
  function connected(){
    markInstalled();
    extensionState.textContent=modern?'扩展已连接 · 点击快讯时间旁的「AI 分析」即可解读。':'选文扩展已连接 · 选中快讯文字即可发送到工作台。';
  }
  function updateDraft() {
    research.disabled = translate.disabled = submit.disabled = !field.value.trim();
    status.textContent = '';
    result.textContent = '';
  }
  field.addEventListener('input',updateDraft);
  window.addEventListener('message',event=>{
    if (event.origin !== feedOrigin || event.source !== frame.contentWindow) return;
    const data = event.data;
    if(data?.type==='trenddesk-extension-ready'){connected();return}
    if (data?.type !== 'trenddesk-news-selection' || typeof data.text !== 'string' || field.disabled) return;
    connected();
    field.value = data.text.trim().slice(0,1200);
    updateDraft();
    field.focus();
  });
  $('fj-form').addEventListener('submit',async event=>{
    event.preventDefault();
    if (submit.disabled || !field.value.trim()) return;
    await runForm(event.submitter===translate,event.submitter===research);
  });
  async function runForm(translating,searching,url){
    field.disabled = profile.disabled = research.disabled = translate.disabled = submit.disabled = true;
    controls();
    result.textContent = '';
    const title=translating?'FinancialJuice · 中文翻译':searching?'FinancialJuice · 联网解读':'FinancialJuice · 快讯解读';
    status.textContent='';aiReading.show(result,{title,pending:translating?'正在翻译原文…':searching?'正在联网查找原文与相关报道…':'正在解读这条消息…'});
    try {
      const payload={text:field.value.trim()};if(searching)payload.source='FinancialJuice';
      if(searching&&typeof url==='string'&&/^https?:\/\//i.test(url)&&url.length<=2048)payload.url=url;
      const answer = await request('/api/news/'+(translating?'translate':searching?'research':'analysis')+'?profile='+profile.value,'POST',payload,searching?390000:200000);
      aiReading.show(result,{title,answer});
      document.dispatchEvent(new Event('trenddesk-ai-usage'));
    } catch(error) {
      aiReading.show(result,{title,error:error.message});
    } finally {
      field.disabled = profile.disabled = false;
      research.disabled = translate.disabled = submit.disabled = !field.value.trim();
      controls();schedule();
    }
  }
})();
