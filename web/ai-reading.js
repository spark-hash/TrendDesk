'use strict';
const aiReading=(()=>{
  const painted=new WeakMap();
  const efforts={default:'模型默认',none:'关闭推理',minimal:'最低',low:'低',medium:'中',high:'高',xhigh:'极高',max:'最高'};
  function stamp(value){
    if(!value)return '';
    if(!/T.*(?:Z|[+-]\d\d:\d\d)$/i.test(value)||!Number.isFinite(Date.parse(value)))return String(value);
    return new Intl.DateTimeFormat('sv-SE',{timeZone:'America/New_York',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}).format(new Date(value))+' ET';
  }
  const inline=s=>esc(s).replace(/\*\*([^*\n]+)\*\*/g,'<b>$1</b>');
  function prose(text){
    const parts=String(text||'').trim().split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
    return parts.map((line,i)=>{
      if(/^#{1,6} /.test(line))return '<h4>'+inline(line.replace(/^#{1,6} /,''))+'</h4>';
      if(/^[-*] /.test(line))return '<p class="ai-bullet">• '+inline(line.slice(2))+'</p>';
      if(i===0){
        const end=line.search(/[。！？]/);
        const lead=end<0?line:line.slice(0,end+1),rest=end<0?'':line.slice(end+1).trim();
        return '<p class="ai-lead">'+inline(lead)+'</p>'+(rest?'<p>'+inline(rest)+'</p>':'');
      }
      return '<p>'+inline(line)+'</p>';
    }).join('');
  }
  function readingBody(a){
    if(a.brief)return newsBriefHtml(a);
    const text=String(a.text||'');
    let facts='',analysis=text;
    const split=text.indexOf('\n\n');
    if(a.section==='交易时段行情'&&split>0){
      facts=text.slice(0,split);analysis=text.slice(split+2);
    }else if(split>0&&/^\d{4}-\d{2}-\d{2} · /.test(text.slice(split+2))){
      facts=text.slice(split+2);analysis=text.slice(0,split);
    }else if(a.section&&/^.+ · .+ · \d{4}-\d{2}-\d{2}[^\n]*\n/.test(text)){
      const end=text.indexOf('\n');facts=text.slice(0,end);analysis=text.slice(end+1);
    }
    return prose(analysis)+(facts?'<details class="ai-facts"><summary>查看本次数据依据</summary>'+prose(facts)+'</details>':'');
  }
  function receipt(a){
    const r=a.receipt||{},t=a.tokens||{};
    if(!a.model&&!a.receipt&&!a.tokens&&!a.generated_at)return '';
    const rows=[['请求模型',r.requested_model||a.model],['返回模型',r.returned_model],
      ['请求推理强度',efforts[r.requested_effort??a.effort??'default']||r.requested_effort||a.effort],
      ['返回推理强度',efforts[r.returned_effort]||r.returned_effort],['输入 tokens',t.input_tokens],
      ['输出 tokens',t.output_tokens],['其中推理 tokens',t.reasoning_tokens],['合计 tokens',t.total_tokens],
      ['生成时间',stamp(a.generated_at)||null],['请求 ID',r.request_id]];
    if(typeof a.cached==='boolean')rows.unshift(['结果来源',a.cached?'本机缓存':'本次 API 调用']);
    return '<details class="ai-call"><summary>调用详情'+(t.total_tokens!=null?' · '+esc(t.total_tokens)+' tokens':'')+
      '</summary><dl>'+rows.map(([k,v])=>'<div><dt>'+k+'</dt><dd>'+esc(v??'未返回')+'</dd></div>').join('')+'</dl></details>';
  }
  function show(host,view){
    if(typeof host==='string')host=$(host);
    if(!view){if(host.firstChild)host.replaceChildren();painted.delete(host);return}
    const {title,context,answer,pending,error,note}=view;
    const labels=[context,answer?.profile==='deep'?'深入分析':answer?.profile==='routine'?'快速解读':'',answer?.cached?'本机缓存':''].filter(Boolean);
    const body=answer?readingBody(answer):'';
    const html='<section class="ai-reading"><header><strong><span class="ai-mark">AI</span>'+esc(title)+'</strong>'+
      (labels.length?'<small>'+labels.map(esc).join(' · ')+'</small>':'')+'</header>'+
      (pending?'<p class="ai-progress">'+esc(pending)+'</p>':'')+(error?'<p class="ai-error"><b>未完成</b> '+esc(error)+'</p>':'')+
      (note?'<p class="ai-note">'+esc(note)+'</p>':'')+
      (body?'<div class="ai-prose">'+body+'</div>'+receipt(answer):'')+'</section>';
    if(painted.get(host)===html&&host.firstElementChild)return;
    const opened=[...host.querySelectorAll('details[open]')].map(el=>el.className).filter(c=>c==='ai-call'||c==='ai-facts');
    host.innerHTML=html;painted.set(host,html);
    for(const name of opened){const el=host.querySelector('.'+name);if(el)el.open=true}
  }
  return {show,stamp};
})();
