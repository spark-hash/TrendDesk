'use strict';
(() => {
  const loaded=document.documentElement.dataset.build;
  let checking=false,reloading=false;
  function readingPosition(){
    if(!scrollY||!['','#market','#studies'].includes(location.hash))return null;
    const details=[...document.querySelectorAll('details[id][open]')].filter(el=>el.getClientRects().length).map(el=>el.id);
    const card=[...document.querySelectorAll('#study-cards article')].find(el=>{
      const r=el.getBoundingClientRect();return r.height&&r.bottom>0&&r.top<innerHeight;
    });
    return {hash:location.hash,y:scrollY,details,card:card?.querySelector('[data-study-ai]')?.dataset.studyAi,top:card?.getBoundingClientRect().top};
  }
  function restoreReading(saved){
    if(!saved||saved.hash!==location.hash)return;
    const stop=new AbortController(),observer=new ResizeObserver(restore);
    function cancel(){stop.abort();observer.disconnect();clearTimeout(timer)}
    function restore(){
      if(saved.hash==='#studies'&&!document.querySelector('#study-cards article'))return;
      if(saved.hash!=='#studies'&&!document.querySelector('#entry-summary')?.textContent)return;
      for(const id of saved.details){const el=document.getElementById(id);if(el?.tagName==='DETAILS')el.open=true}
      const card=saved.card&&document.querySelector('#study-cards [data-study-ai="'+CSS.escape(saved.card)+'"]')?.closest('article');
      const y=card?scrollY+card.getBoundingClientRect().top-saved.top:saved.y;
      window.scrollTo(0,y);cancel();
    }
    const timer=setTimeout(cancel,15000);
    for(const event of ['wheel','touchstart','pointerdown','keydown','hashchange'])
      window.addEventListener(event,cancel,{signal:stop.signal,passive:true});
    observer.observe(document.body);
    restore();
  }
  restoreReading(updateView?.reading);
  async function check(){
    if(checking||reloading||document.hidden)return;
    checking=true;
    try{
      const health=await request('/api/health','GET',undefined,5000);
      if(health.app!=='trenddesk'||!/^\w{20}$/.test(health.ui_build||'')||health.ui_build===loaded)return;
      if(document.querySelector('dialog[open]'))return;
      history.replaceState({...history.state,trenddeskUpdate:{selected,timeframe,mode,studyPeriod:window.currentStudyPeriod?.(),reading:readingPosition()}},'');
      reloading=true;
      location.reload();
    }catch{/* Keep the current view while the local service restarts. */}
    finally{checking=false}
  }
  setInterval(check,15000);
  window.addEventListener('pageshow',check);
  window.addEventListener('focus',check);
  document.addEventListener('visibilitychange',check);
  document.addEventListener('close',check,true);
})();
