'use strict';
(() => {
  let busy=false,nextCheck=0,timer;
  const stamp=value=>new Date(value).toLocaleString('sv-SE',{timeZone:'America/New_York',hour12:false}).slice(0,16)+' ET';
  function period(day,frequency){
    if(!day)return '等待本期读数';
    if(frequency==='week')return '截至 '+day+' 当周';
    if(frequency==='quarter')return day.slice(0,4)+' 年第 '+Math.ceil(Number(day.slice(5,7))/3)+' 季度';
    return day.slice(0,4)+' 年 '+Number(day.slice(5,7))+' 月';
  }
  function value(n,row){return n==null?'未取得':number(n,row.digits)+(row.unit==='%'?'%':' '+esc(row.unit))}
  function cell(n,row,reference){
    return '<td><strong>'+value(n,row)+'</strong>'+(reference?'<small>'+esc(reference)+'</small>':'')+'</td>';
  }
  function card(report){
    const waiting=report.status==='pending';
    const status=report.cached?'待重新核对 · 已保存版本':waiting?'等待数据同步':report.status==='partial'?'部分读数缺失':'已公布';
    const rows=report.rows.map(row=>{
      const revised=row.revision_status==='revised';
      const change=revised?row.revised_previous-row.previous:null;
      const revisionText=change==null?(row.revision_status==='unchanged'?'未修订':'缺少可比版本'):
        '较原值 '+(change>0?'+':'')+number(change,row.digits)+(row.unit==='%'?' 个百分点':' '+row.unit);
      const previous=period(row.previous_period,report.frequency);
      return '<tr><th scope="row"><a href="'+esc(row.source)+'" target="_blank" rel="noreferrer">'+esc(row.title)+' ↗</a></th>'+
        cell(row.actual,row,row.actual_note||(row.prior_estimate!=null?'同季度上次估计 '+value(row.prior_estimate,row):''))+
        cell(row.previous,row,previous)+
        '<td'+(revised?' class="macro-revised"':'')+'><strong>'+value(row.revised_previous,row)+'</strong><small>'+esc(previous+' · '+revisionText)+'</small></td></tr>';
    }).join('');
    const older=report.rows.flatMap(row=>(row.revisions||[]).filter(r=>r.period!==row.previous_period).map(r=>
      '<li>'+esc(row.title)+' · '+esc(period(r.period,report.frequency))+'：'+value(r.before,row)+' → '+value(r.after,row)+'</li>'));
    return '<article class="macro-release" data-release-group="'+esc(report.group)+'"><header><div><h4>'+esc(report.title)+'</h4><p>'+
      esc((waiting?'计划发布 ':'发布 ')+stamp(report.published)+' · '+report.agency)+'</p></div><span class="release-state" data-state="'+(waiting||report.cached?'pending':'ready')+'">'+esc(status)+'</span></header>'+
      '<p class="release-period">'+esc(period(report.period,report.frequency))+'</p>'+
      (waiting?'<p class="muted">'+esc(report.note)+'</p>':'<div class="release-table-scroll"><table><thead><tr><th>指标</th><th>实际值</th><th>前期原值</th><th>前期修订值</th></tr></thead><tbody>'+rows+'</tbody></table></div>')+
      (older.length?'<details><summary>更早期修订（'+older.length+' 项）</summary><ul>'+older.join('')+'</ul></details>':'')+
      '<footer><a href="'+esc(report.source)+'" target="_blank" rel="noreferrer">官方发布 ↗</a> · <a href="'+esc(report.calendar_source)+'" target="_blank" rel="noreferrer">发布日期 ↗</a>'+
      (report.after_vintage?' · 发布前版本 '+esc(report.before_vintage)+' / 发布后版本 '+esc(report.after_vintage):'')+
      (report.source_updated?'<span>来源更新 '+esc(stamp(report.source_updated))+'</span>':'')+'</footer></article>';
  }
  function render(data){
    $('macro-releases').innerHTML=data.items.map(card).join('')||'<p class="muted">'+(data.busy?'正在获取各类报告的最新公布值与前期修订…':'暂未取得可核对的公布值，请稍后刷新。')+'</p>';
    $('macro-releases-status').textContent=(data.busy?'正在更新 · ':'')+(data.checked?'最近检查 '+stamp(data.checked):'首次读取')+' · 覆盖 '+data.coverage.length+' 类报告';
    $('macro-releases-errors').textContent=data.errors.map(e=>e.title+'：'+e.message).join('；');
  }
  async function load(manual=false){
    if(busy||(!manual&&Date.now()<nextCheck))return;
    clearTimeout(timer);busy=true;
    try{
      const data=await request('/api/macro/releases?refresh='+manual,'GET',undefined,10000);
      render(data);nextCheck=Date.now()+(data.busy?2000:300000);
      if(data.busy)timer=setTimeout(()=>{if(!document.hidden&&!$('macro-section').hidden)load()},2100);
    }catch(e){
      nextCheck=Date.now()+15000;
      $('macro-releases-errors').textContent='本次读取失败 · '+e.message+'；已显示的数据保持原样。';
    }finally{busy=false}
  }
  window.loadMacroReleases=load;
  setInterval(()=>{if(!document.hidden&&!$('macro-section').hidden)load()},30000);
})();
