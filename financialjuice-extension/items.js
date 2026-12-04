'use strict';
(() => {
  const origin=location.ancestorOrigins[0];
  if(!['http://127.0.0.1:8765','http://localhost:8765'].includes(origin))return;
  const send=(action,data={})=>chrome.runtime.sendMessage({action,...data}).catch(()=>{});
  const translations=new Map(),partsByNode=new WeakMap();
  let enabled=false,lastSnapshot='',timer,busy=false;
  const observer=new MutationObserver(()=>{if(!timer)timer=setTimeout(scan,100)});
  function split(text){
    const chars=Array.from(text),chunks=[];
    while(chars.length){
      let n=Math.min(chars.length,850);
      if(n<chars.length){let j=n;while(j>500&&!/\s/.test(chars[j-1]))j--;if(j>500)n=j}
      const part=chars.splice(0,n).join('').trim();if(part)chunks.push(part);
    }
    return chunks;
  }
  function addAction(row,time){
    let button=time.querySelector('.td-fj-analyze');
    if(!button){
      button=document.createElement('button');button.type='button';button.className='td-fj-analyze';
      button.style.cssText='display:inline-block;vertical-align:baseline;margin-left:8px;padding:0 5px;border:1px solid #668675;border-radius:3px;background:#24382f;color:#d0f5d6;font:12px/16px sans-serif;cursor:pointer';
      button.textContent='AI 分析';time.append(button);
      button.addEventListener('click',e=>{
        e.preventDefault();e.stopPropagation();
        if(!e.isTrusted||busy)return;
        const title=row.querySelector('.headline-title'),body=row.querySelector('.headline-content'),link=title?.querySelector('a[href]');
        const excerpt=title?.innerText?.trim();
        if(!excerpt)return;
        const paragraphs=Array.from(body?.children||[]).filter(n=>!n.classList.contains('td-fj-zh')&&n.getClientRects().length).map(n=>n.innerText?.trim()).filter(Boolean);
        const url=link&&/^https?:$/.test(link.protocol)?link.href:'';
        send('analyze',{text:[excerpt,...paragraphs].join('\n').slice(0,1200),url});
      });
    }
    button.disabled=busy;
  }
  function scan(){
    clearTimeout(timer);timer=0;observer.disconnect();
    const texts=new Set();
    try{
      for(const row of document.querySelectorAll('#mainFeed .feedWrap')){
        const title=row.querySelector('.headline-title'),time=row.querySelector('.time');
        if(!title||!time)continue;
        addAction(row,time);
        if(!enabled)continue;
        const body=row.querySelector('.headline-content');
        const paras=body?Array.from(body.querySelectorAll('p')).filter(n=>!n.closest('.td-fj-zh')):[];
        for(const node of [title,...(paras.length?paras:body?[body]:[])]){
          if(!node.getClientRects().length)continue;
          const raw=node.innerText.trim();if(!raw)continue;
          let parts=partsByNode.get(node);
          if(!parts||parts.raw!==raw){parts={raw,chunks:split(raw)};partsByNode.set(node,parts)}
          for(const t of parts.chunks)texts.add(t);
          let out=node.nextElementSibling;
          if(!out?.classList.contains('td-fj-zh')){out=document.createElement('div');out.className='td-fj-zh';out.lang='zh-CN';out.style.cssText='padding:2px 0 4px;color:inherit;font:inherit';node.after(out)}
          const complete=parts.chunks.every(t=>translations.has(t));
          const zh=complete?parts.chunks.map(t=>translations.get(t)).join(''):'';
          out.hidden=!complete;if(out.textContent!==zh)out.textContent=zh;
        }
      }
      if(!enabled)for(const out of document.querySelectorAll('.td-fj-zh'))out.remove();
      const snapshot=JSON.stringify([...texts]);
      if(enabled&&snapshot!==lastSnapshot){lastSnapshot=snapshot;send('items',{texts:[...texts]})}
    }finally{observer.observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['class','style','hidden']})}
  }
  window.addEventListener('message',event=>{
    if(event.origin!==origin||event.source!==parent)return;
    const m=event.data;
    if(m?.type==='trenddesk-extension-ping'){send('ready');return}
    if(m?.type==='td-fj-options'){
      if(enabled!==m.enabled){lastSnapshot='';enabled=m.enabled===true}
      busy=m.busy===true;scan();
    }else if(m?.type==='td-fj-translations'&&Array.isArray(m.pairs)){
      for(const [t,zh] of m.pairs)translations.set(t,zh);
      scan();
    }
  });
  scan();send('ready');
})();
