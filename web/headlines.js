'use strict';
(()=>{
  const newsResults=new Map();
  function newsOutput(item){
    const box=item.querySelector('[data-news-result]'),button=item.querySelector('[data-news-research]');
    const entry=newsResults.get(item.dataset.link);
    button.disabled=!!entry?.pending;
    button.textContent=entry?.pending?'正在检索…':entry?.open&&entry.answer?'收起分析':'AI 联网分析';
    button.setAttribute('aria-expanded',String(!!entry?.open));
    box.hidden=!entry?.open;
    aiReading.show(box,entry?.open?{title:item.dataset.source+' · 新闻解读',context:aiReading.stamp(item.dataset.published),
      answer:entry.answer,error:entry.error,pending:entry.pending?'正在联网核实标题、原文与相关报道…':''}:null);
  }
  $('macro-news').addEventListener('click',async e=>{
    const search=e.target.closest('[data-news-research]');
    if(search){
      const row=search.closest('[data-link]'),{link,original,source,published}=row.dataset;
      const profile=$('macro-profile').value,previous=newsResults.get(link);
      if(previous?.pending)return;
      if(previous?.answer&&previous.profile===profile){previous.open=!previous.open;newsOutput(row);return}
      const entry={pending:true,open:true,profile};newsResults.set(link,entry);newsOutput(row);
      try{
        entry.answer=await request('/api/news/research?profile='+profile,'POST',{text:original,url:link,source,published},390000);
        document.dispatchEvent(new Event('trenddesk-ai-usage'));
      }catch(err){entry.error='联网分析失败 · '+err.message}
      finally{entry.pending=false;for(const item of $('macro-news').querySelectorAll('[data-link]'))if(item.dataset.link===link)newsOutput(item)}
      return;
    }
  });
  const host=$('macro-news'),toggle=$('translate-news'),feedback=$('translation-status');
  const feeds=[],translations=new Map();
  let enabled=localStorage.getItem('td-translate-news')==='on',working=false,problem='',timer;
  const active=()=>!document.hidden&&!$('macro-section').hidden&&!host.closest('[data-macro-pane]').hidden;
  function paintTranslations(){
    toggle.setAttribute('aria-pressed',String(enabled));
    for(const row of host.querySelectorAll('[data-original]')){
      const title=row.dataset.original,translated=enabled&&translations.get(title);
      row.querySelector('[data-title]').textContent=(translated||title)+' ↗';
      row.querySelector('[data-title]').title=translated?title:'';
    }
    feedback.textContent=enabled?(problem|| (working?'正在翻译新标题…':'自动翻译已开启 · GPT-6 Luna · 无推理')):'';
    $('translation-retry').hidden=!enabled||!problem;
  }
  function queueTranslation(delay=100){
    clearTimeout(timer);
    if(enabled&&!working&&!problem)timer=setTimeout(translate,delay);
  }
  async function translate(){
    if(!active()||!enabled||working||problem)return;
    const titles=[...new Set(Array.from(host.querySelectorAll('[data-original]'),r=>r.dataset.original))].filter(t=>!translations.has(t)).slice(0,12);
    if(!titles.length)return;
    working=true;paintTranslations();
    let delay=100;
    try{
      const result=await request('/api/news/translate-headlines','POST',{titles},200000);
      for(const t of titles){
        if(!result.translations[t])throw new Error('标题译文不完整');
        translations.set(t,result.translations[t]);
      }
      if(!result.cached)document.dispatchEvent(new Event('trenddesk-ai-usage'));
    }catch(e){
      if(e.message.includes('已有 AI 请求'))delay=5000;
      else problem='自动翻译暂停 · '+e.message;
    }finally{working=false;paintTranslations();queueTranslation(delay)}
  }
  toggle.onclick=()=>{
    enabled=!enabled;localStorage.setItem('td-translate-news',enabled?'on':'off');
    problem='';paintTranslations();queueTranslation();
  };
  $('translation-retry').onclick=()=>{problem='';paintTranslations();queueTranslation()};
  function makeRow(feed,n){
    const el=document.createElement('article');
    el.className='headline-item';
    Object.assign(el.dataset,{original:n.title,link:n.url,source:feed.name,published:n.published});
    el.innerHTML='<a href="'+esc(n.url)+'" target="_blank" rel="noreferrer"><small class="muted">'+esc(timeText(n.published))+' ET</small><span>'+gradeBadge(headlineGrade(n.title))+' <b data-title></b></span></a><button type="button" class="text-button" data-news-research title="联网查找原文与公开报道">AI 联网分析</button><div data-news-result role="status" hidden></div>';
    newsOutput(el);return el;
  }
  function updateRows(feed,items){
    const box=feed.list.parentElement;
    const anchor=box.scrollTop>4?Array.from(feed.list.children).find(r=>r.offsetTop+r.offsetHeight>box.scrollTop):null;
    const top=anchor?.getBoundingClientRect().top;
    for(const n of items){
      if(n.translation)translations.set(n.title,n.translation);
      let row=feed.rows.get(n.url);
      if(row&&row.dataset.original===n.title&&row.dataset.published===n.published)continue;
      if(row){newsResults.delete(n.url);row.remove()}
      row=makeRow(feed,n);
      const after=Array.from(feed.list.children).find(el=>el.dataset.published<n.published||(el.dataset.published===n.published&&el.dataset.link<n.url));
      feed.list.insertBefore(row,after||null);
      feed.rows.set(n.url,row);
    }
    if(anchor?.isConnected)box.scrollTop+=anchor.getBoundingClientRect().top-top;
    paintTranslations();queueTranslation();
  }
  function fetchPage(feed,cursor){
    const params=new URLSearchParams({source:feed.code});
    if(cursor){params.set('before_time',cursor[0]);params.set('before_url',cursor[1])}
    return request('/api/news/feed?'+params,'GET',undefined,25000);
  }
  async function load(feed,older=false){
    if(feed.busy||(older&&!feed.next))return;
    feed.busy=true;feed.more.disabled=true;
    try{
      let page=await fetchPage(feed,older?feed.next:null);
      const seen=feed.rows,initial=!seen.size,all=[...page.items];
      // Fill the gap if an entire page of headlines arrived between two polls.
      while(!older&&!initial&&page.next&&!page.items.some(n=>seen.has(n.url))){
        page=await fetchPage(feed,page.next);all.push(...page.items);
      }
      if(initial||older)feed.next=page.next;
      else if(!feed.next&&page.next&&!seen.has(page.next[1]))feed.next=page.next;
      updateRows(feed,all);
      feed.status.textContent=(page.cached?'来源暂不可用 · 显示本机记录':'最近检查')+' '+timeText(page.checked)+' ET';
      feed.more.hidden=!feed.next;
      feed.end.textContent=feed.next?'':seen.size?'已到近 30 天本机收录的最早一条':'近 30 天暂无已收录新闻';
    }catch(e){
      feed.status.textContent='新闻更新失败 · '+e.message;
    }finally{feed.busy=false;feed.more.disabled=false}
  }
  for(const [code,name] of [['fed','美联储公告'],['markets','MarketWatch 要闻']]){
    const panel=document.createElement('section');
    panel.innerHTML='<h4>'+name+'</h4><small class="muted" data-status>正在读取…</small><div class="news-scroll" tabindex="0" aria-label="'+name+'"><div data-list></div><button type="button" class="text-button" data-more hidden>加载更多</button><small class="muted" data-end></small></div>';
    host.append(panel);
    const feed={code,name,list:panel.querySelector('[data-list]'),more:panel.querySelector('[data-more]'),end:panel.querySelector('[data-end]'),status:panel.querySelector('[data-status]'),rows:new Map(),next:null,busy:false};
    feeds.push(feed);
    feed.more.onclick=()=>load(feed,true);
    const observer=new IntersectionObserver(entries=>{if(entries[0].isIntersecting&&active())load(feed,true)},{rootMargin:'0px 0px 24px 0px'});
    observer.observe(feed.more);
  }
  window.refreshHeadlines=()=>{for(const feed of feeds)load(feed);queueTranslation()};
  document.addEventListener('visibilitychange',()=>{if(active())window.refreshHeadlines()});
  setInterval(()=>{if(active())window.refreshHeadlines()},30000);
  paintTranslations();
})();
