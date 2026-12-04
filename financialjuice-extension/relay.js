'use strict';
chrome.runtime.onMessage.addListener((message,sender)=>{
  if(sender.id!==chrome.runtime.id||!sender.tab||sender.frameId<=0||
     !sender.url?.startsWith('https://feed.financialjuice.com/widgets/headlines.aspx'))return;
  if(!['ready','items','analyze'].includes(message?.action))return;
  chrome.tabs.sendMessage(sender.tab.id,message,{frameId:0}).catch(()=>{});
});
