'use strict';
if(['http://127.0.0.1:8765','http://localhost:8765'].includes(location.origin)){
  window.addEventListener('message',event=>{
    if(event.source===window&&event.origin===location.origin&&event.data?.type==='td-fj-check-install'){
      window.postMessage({type:'td-fj-installed'},location.origin);
    }
  });
  chrome.runtime.onMessage.addListener((message,sender)=>{
    if(sender.id===chrome.runtime.id)window.postMessage({type:'td-fj-items',message},location.origin);
  });
}
