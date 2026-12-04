'use strict';
(() => {
  const routes=new Map([
    ['market',['market','行情看板']],
    ['studies',['stock','个股研究','structure']],
    ['intraday',['stock','个股研究','intraday']],
    ['fundamental',['stock','个股研究','fundamental']],
    ['longterm',['stock','个股研究','longterm']],
    ['research',['stock','个股研究']],
    ['stock-turns',['stock','个股研究']],
    ['market-top',['news','宏观与新闻']],
    ['market-trend',['news','宏观与新闻']],
    ['macro-section',['news','宏观与新闻']],
    ['market-sentiment',['news','宏观与新闻']],
    ['macro-bubble',['news','宏观与新闻']],
    ['macro-bottom',['news','宏观与新闻']],
    ['financialjuice',['news','宏观与新闻']],
    ['events-section',['events','信号与回测']],
    ['study-journal',['events','信号与回测']],
    ['backtest-section',['events','信号与回测']]
  ]);
  function setCurrent(link,active){
    if(active)link.setAttribute('aria-current','page');
    else link.removeAttribute('aria-current');
  }
  function syncTickerControl(){
    const id=location.hash.slice(1);
    $('ticker-control').hidden=routes.get(id)?.[0]!=='stock' &&
      !(id==='events-section' && $('event-filter').value==='selected') &&
      !(id==='study-journal' && $('journal-scope').value==='current');
  }
  function show(){
    let target=location.hash.slice(1);
    if(target==='market-top'||target==='macro-bottom'){
      target='market-trend';history.replaceState(null,'','#market-trend');
    }
    const id=routes.has(target)?target:'market';
    const [area,title,study]=routes.get(id);
    const macroPane={'macro-section':'all','macro-bottom':'bottom','macro-bubble':'bubble'}[id];
    const turnView=id==='stock-turns'||id==='market-top';
    const view=study?'studies':turnView?'turns':macroPane?'macro-section':id;
    for(const el of document.querySelectorAll('[data-view]'))el.hidden=el.dataset.view!==view;
    $('view-tools').hidden=!['stock','news','events'].includes(area);
    syncTickerControl();
    $('stock-links').hidden=area!=='stock';
    $('news-links').hidden=area!=='news';
    $('journal-links').hidden=area!=='events';
    for(const link of document.querySelectorAll('.primary-nav a'))setCurrent(link,link.dataset.area===area);
    for(const link of document.querySelectorAll('#view-tools nav a'))setCurrent(link,link.hash==='#'+id);
    const subsection=document.querySelector('#view-tools nav a[aria-current]')?.textContent;
    $('view-area').textContent=subsection?title:'美股趋势工作台';
    $('view-title').textContent=subsection||title;
    document.title=[subsection,title,'TrendDesk'].filter(Boolean).join(' · ');
    if(study)window.openStudySection(study);
    window.syncNavSymbol?.();
    if(turnView)window.syncTurns();
    if(id==='market-trend')window.openMarketTrend();
    if(id==='market-sentiment'||id==='macro-section')window.loadSentiment();
    if(macroPane)window.openMacro(macroPane);
    if(id==='study-journal')window.openJournal();
    if(id==='backtest-section')window.openBacktests();
    if(id==='financialjuice'&&!$('fj-frame').hasAttribute('src'))$('fj-frame').src=$('fj-frame').dataset.src;
    if(id==='market'&&state)drawChart();
    window.scrollTo(0,0);
  }
  let optionsKey='';
  window.syncNavSymbol=()=>{
    window.syncTurns();
    if(!state)return;
    const minute=location.hash==='#intraday';
    const stocks=[...new Set([...state.watchlist.filter(s=>minute||!s.startsWith('.')),'SPY','QQQ',selected])];
    const signature=stocks.join(',');
    if(signature!==optionsKey){
      $('view-symbol').replaceChildren(...stocks.map(s=>new Option(indexEtfs[s]?s+' · '+indexLabels[indexEtfs[s]][0]:s,s)));
      optionsKey=signature;
    }
    $('view-symbol').value=(minute&&activeIndex())||selected;
  };
  $('view-symbol').onchange=e=>{
    selectSymbol(e.target.value);
    window.syncJournal();
  };
  $('event-filter').addEventListener('change',syncTickerControl);
  $('journal-scope').addEventListener('change',syncTickerControl);
  window.addEventListener('hashchange',show);
  show();
  window.syncNavSymbol();
})();
