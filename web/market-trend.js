'use strict';
(()=>{
  let latest=null, timer=null, waiting=false, events=[],report=null,analyzing=false;
  const n=(x,d=1)=>x==null?'—':number(x,d), pc=x=>x==null?'—':n(x)+'%', side=s=>s==='top'?'顶部':'底部';
  const table=(heads,rows)=>'<div style="overflow:auto"><table><thead><tr>'+heads.map(v=>'<th>'+esc(v)+'</th>').join('')+
    '</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(v=>'<td>'+esc(String(v??'—'))+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
  const details=(title,body)=>'<details><summary>'+esc(title)+'</summary>'+body+'</details>';
  const outcome=(data)=>table(['交易日','方向收益','最大回撤','最大有利波动','最大不利波动'],Object.entries(data??{}).map(([h,v])=>
    [h,pc(v?.ret),pc(v?.dd),pc(v?.mfe),pc(v?.mae)]));
  function factors(list){
    return list.map(f=>'<p><b>'+esc(f.name)+'</b>　'+n(f.points)+' / '+n(f.weight,0)+' 分 · 可评估 '+n(f.coverage)+' 分<br>'+
      esc(f.rule)+'<br><small>'+Object.entries(f.raw).map(([k,v])=>esc(k)+' '+n(v,2)).join('　')+'<br>'+
      esc(f.source)+' · '+esc(f.date||'缺少有效日期')+'</small></p>').join('');
  }
  function episode(e){
    return details(side(e.side)+'预警 · '+e.day+' · '+e.status,
      '<p>首次收盘 '+n(e.price,2)+'，首次评分 '+n(e.score)+'，最高 '+n(e.peak)+'。观察 '+e.duration+' 个交易日。'+
      '收盘'+(e.side==='top'?'越过':'跌破')+' '+n(e.reference,2)+' 失效。结局 '+esc(e.resolved||'仍在观察')+'，收盘 '+n(e.resolved_price,2)+
      '。期间最大有利波动 '+pc(e.mfe)+'，最大不利波动 '+pc(e.mae)+'。</p>'+
      details('首次触发证据',factors(e.snapshot))+ (e.status==='已确认'?details('确认后的表现',outcome(e.after)):''));
  }
  function render(x){
    const mods=Object.entries(x.modules).map(([k,m])=>{
      const partial=m.coverage<99.99;
      const score=partial?n(m.earned)+'–'+n(m.upper):n(m.earned);
      const coverage=(m.coverage<60?'证据不足 · ':'')+(partial?'已获 '+n(m.earned)+' 分 · ':'')+'覆盖 '+pc(m.coverage);
      const hist=x.validation?.[k];
      const note=hist?(hist.n?'历史 '+hist.n+' 轮预警中，提前 '+hist.timing.early+' 轮，同日 '+hist.timing.same+' 轮，滞后 '+hist.timing.late+' 轮。':
        '固定门槛历史触发 0 次，预警能力待验证。'):'';
      return '<div><b>'+esc(m.title)+'</b><h3>'+score+' <small>/ 100</small></h3><small>'+coverage+
        '</small>'+(note?'<p class="small">'+esc(note)+'</p>':'')+details('计算依据',factors(m.factors))+'</div>';
    }).join('');
    const watches=['top','bottom'].map(s=>{
      const e=x.last_episode[s];
      return '<p>'+side(s)+' · '+(x.today[s]?'今日满足预警':'今日未满足预警')+'。'+(e?'最近一轮 '+esc(e.day)+'，'+esc(e.status)+'。':'暂无已记录的预警。')+'</p>';
    }).join('');
    const breadth=Object.entries(x.breadth.values).map(([k,v])=>[k,n(v,k.startsWith('MA')?1:0)+(k.startsWith('MA')?'%':'')]);
    const sim=x.similar.map(v=>details(v.day+' · 相似度 '+n(v.similarity)+'/100',
      '<p>重合特征 '+pc(100*v.coverage)+' · 当时宏观风险 '+n(v.macro[0])+' 分，可评估 '+pc(v.macro[1])+'。</p>'+
      table(['对照','特征','当时','当前'],[...v.alike.map(f=>['接近',f.name,n(f.then,2),n(f.now,2)]),...v.different.map(f=>['差异',f.name,n(f.then,2),n(f.now,2)])])+outcome(v.outcomes))).join('');
    $('mt-reading').innerHTML='<h3>'+esc(x.state)+'</h3><p>短期 · '+esc(x.stage)+'　中期均线 · '+esc(x.medium)+'　SPY 复权收盘 '+n(x.close,2)+'</p>'+
      '<p class="muted small">五项分别衡量证据强弱。缺少数据时显示可能的分数范围；历史命中率见下方回测。</p><div class="bubble-axes">'+mods+'</div>'+watches+
      details('市场广度 · '+(x.breadth.date||'无近期数据')+(x.breadth.date!==x.date?' · 滞后':'')+(x.breadth.adequate?'':' · 证据不足'),table(['成分股指标','读数'],breadth)+
        '<p>使用当日实际成员。均线比例按有效样本计算，新高低为252个交易日收盘纪录；低于90%覆盖的分项不参与评分。</p>')+
      details('波动率、信用与宏观数据', '<p>VIX/VIX3M '+n(x.features['VIX/VIX3M'],3)+' · 两个期限的隐含波动率指数比值。未覆盖：'+
        esc(x.unavailable.join('、'))+'。</p>'+table(['系列','最新值','观测日期','已公开版本','来源','状态'],
          x.macro.map(r=>[r.code,n(r.value,3),r.date,r.vintage,r.provider,r.value==null?'缺失':r.stale?'过期':'可用'])))+
      details('跨指数与行业表现',table(['ETF','1日','5日','10日','20日'],Object.entries(x.cross).map(([s,r])=>[s,...[1,5,10,20].map(k=>pc(r[k]))])))+
      details('市场状态切换',table(['日期','之前','之后','切换原因'],x.changes.map(r=>[r.day,r.before,r.after,r.reason])))+
      details('历史相似行情', '<p>使用已走满60日的历史样本进行标准化和距离比较。相邻匹配至少相隔60个交易日。</p>'+sim);
  }
  window.openMarketTrend=async(force=false)=>{
    if(waiting)return;
    waiting=true;clearTimeout(timer);
    try{
      $('mt-status').textContent='正在读取市场快照…';
      const x=await request('/api/market-trend?refresh='+force);
      if(x.date && latest?.checked!==x.checked){
        latest=x;render(x);events=[];report=null;$('mt-events').textContent=$('mt-replay').textContent=$('mt-answer').textContent='';
        if($('mt-archive').open)await more();if($('mt-study').open)await replay();
      }
      $('mt-status').textContent=[x.date?'评分截止 '+x.date+' 美东收盘 · '+x.version:'正在准备历史数据',
        x.stale?'所需最近收盘 '+x.expected:'',x.checked?'最近整理 '+x.checked.slice(0,16).replace('T',' ')+' UTC':'',
        x.busy?'正在更新数据与回测':'',x.error].filter(Boolean).join('　');
      $('mt-ai').disabled=analyzing||!x.date||x.stale;
      if(x.busy)timer=setTimeout(()=>{if(!$('market-trend').hidden)window.openMarketTrend()},4000);
    }catch(e){$('mt-status').textContent=e.message}finally{waiting=false}
  };
  async function more(){
    $('mt-more').disabled=true;
    try{const x=await request('/api/market-trend/history?offset='+events.length);
      events.push(...x.rows);$('mt-events').innerHTML=events.map(episode).join('')||'暂无预警记录';$('mt-more').hidden=events.length>=x.total;
    }catch(e){$('mt-events').textContent=e.message}finally{$('mt-more').disabled=false}
  }
  function group(r){
    const heads=['方向','预警','标注极值','配对','提前','同日','滞后','未配对','配对率','95%参考区间','极值覆盖率','平均提前日','确认延迟日'];
    const ratio=v=>v==null?'—':pc(100*v);
    return table(heads,Object.entries(r).map(([k,s])=>[side(k),s.n,s.events,s.hits,s.timing.early,s.timing.same,s.timing.late,s.timing.unmatched,ratio(s.valid),s.interval?.map(ratio).join('–')||'—',ratio(s.recall),n(s.lead),n(s.delay)]))+
      table(['方向','交易日','样本','上涨/下跌命中','平均方向收益','25%分位','中位','75%分位','最差单次回撤','MAE中位','MFE中位'],
      Object.entries(r).flatMap(([k,s])=>Object.entries(s.outcomes).map(([days,o])=>[side(k),days,o.n,...[o.win,o.avg,o.q25,o.median,o.q75,o.dd,o.mae,o.mfe].map(pc)])));
  }
  async function replay(){
    if(report)return;
    try{const x=await request('/api/market-trend/replay');if(!x.groups)return;report=x;
      const all=x.groups['全部'];
      $('mt-replay').innerHTML='<p>'+esc(x.dates.join(' 至 '))+'。'+['top','bottom'].map(s=>side(s)+'预警 '+all[s].n+' 次，其中 '+all[s].hits+' 次配对到历史极值').join('；')+'。</p><p>'+esc(x.rule)+'</p>'+
        Object.entries(x.groups).map(([name,r])=>details(name,group(r))).join('')+
        details('移除单项证据的对照','<p>在同一门槛下移除指定因子的得分，反映对报警频率和覆盖的影响。</p>'+
          table(['方向','移除项','预警次数','配对数','有效率','漏报率'],x.ablations.map(a=>[side(a.side),a.removed,a.n,a.hits,
            a.valid==null?'—':pc(100*a.valid),a.miss==null?'—':pc(100*a.miss)])))+
        details('Walk-forward · 逐年样本外', '<p>每年仅用过去年份选择门槛，按预警准确率与极值召回率的调和平均数（F1）评估。顶部对照 15、20、25、30、35、40、45、48、52、56 分，底部对照 48、52、56 分。训练与验证相隔60个交易日，只使用训练期内已成熟的极值。线上门槛固定52分。</p>'+
          '<p>价格基准用本日收盘与此前20个收盘均值比较。首次站到另一侧记一次，上穿观察底部、下穿观察顶部；相等沿用上一侧。三种方案使用同年、同标签与同一配对规则，跨年不配对。</p>'+
          table(['样本外合计','方案','预警','标注极值','配对','提前','同日','滞后','未配对','配对率','极值覆盖率'],['top','bottom'].flatMap(s=>[['selected','逐年选门槛'],['baseline','固定52分'],['price_only','价格均线基准']].map(([key,title])=>{
            const rows=x.folds.filter(f=>f.side===s).map(f=>key==='selected'?f:f[key]);
            const sum=k=>rows.reduce((a,r)=>a+r[k],0),count=sum('n'),hits=sum('hits'),labels=sum('events');
            const timing=k=>rows.reduce((a,r)=>a+r.timing[k],0);
            return [side(s),title,count,labels,hits,...['early','same','late','unmatched'].map(timing),count?pc(100*hits/count):'—',labels?pc(100*hits/labels):'—'];
          })))+
          table(['年份','方向','门槛','预警','标注极值','配对','提前','同日','滞后','未配对率','漏报率'],x.folds.map(f=>[f.year,side(f.side),f.gate,f.n,f.events,f.hits,f.timing.early,f.timing.same,f.timing.late,
            f.false==null?'—':pc(100*f.false),f.miss==null?'—':pc(100*f.miss)])))+
        '<p>同一危机中的信号与持有期可能重叠；样本少时比率波动较大。</p>';
    }catch(e){$('mt-replay').textContent=e.message}
  }
  $('mt-archive').ontoggle=()=>{if($('mt-archive').open&&!events.length)more()};
  $('mt-study').ontoggle=()=>{if($('mt-study').open)replay()};
  $('mt-more').onclick=more;
  $('mt-refresh').onclick=()=>window.openMarketTrend(true);
  $('mt-ai').onclick=async()=>{
    if(!latest||analyzing)return;
    const day=latest.date,title='美股市场趋势';analyzing=true;$('mt-ai').disabled=true;
    aiReading.show('mt-answer',{title,context:day,pending:'正在解读市场证据…'});
    try{const r=await request('/api/market-trend/analysis?as_of='+day+'&profile='+$('mt-profile').value,'POST',undefined,210000);
      if(latest?.date===day)aiReading.show('mt-answer',{title,context:day,answer:r});
      document.dispatchEvent(new Event('trenddesk-ai-usage'));
    }catch(e){if(latest?.date===day)aiReading.show('mt-answer',{title,context:day,error:e.message})}finally{analyzing=false;$('mt-ai').disabled=latest?.stale??true}
  };
})();
