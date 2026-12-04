'use strict';
const indexReference=(()=>{
  const cache=new Map(), periods=[5,5,20,20], edges=['低','高','低','高'];
  for(const scope of ['market','minute']){
    const selector=document.getElementById(scope+'-index-benchmark'),key='td-'+scope+'-index-benchmark';
    const saved=localStorage.getItem(key);
    if([...selector.options].some(o=>o.value===saved))selector.value=saved;
    selector.onchange=()=>{
      localStorage.setItem(key,selector.value);
      document.dispatchEvent(new Event('index-levels-ready'));
    };
  }
  function at(rows,time){
    const stamp=Date.parse(time)/1000;
    let lo=0,hi=rows?.length||0;
    while(lo<hi){const mid=(lo+hi)>>>1;if(rows[mid][0]<=stamp)lo=mid+1;else hi=mid}
    const row=rows?.[lo-1];
    return row&&stamp-row[0]<=7*86400?row:null;
  }
  function load(etf){
    let record=cache.get(etf);
    if(!record){record={expires:0};cache.set(etf,record)}
    if(!record.pending&&Date.now()>=record.expires){
      record.pending=true;
      request('/api/index-reference/'+etf,'GET',undefined,40000).then(result=>{
        record.data=result;record.expires=Date.now()+(result.rows.length?900000:60000);
      }).catch(()=>{record.data=null;record.expires=Date.now()+60000}).finally(()=>{
        record.pending=false;document.dispatchEvent(new Event('index-levels-ready'));
      });
    }
    return record;
  }
  function show(scope,enabled,points,bars,x,y,lo,hi,step,tipAttr){
    const input=$(scope+'-index-levels'),summary=$(scope+'-index-band');
    const available=enabled&&mode==='live';
    const matched=Object.hasOwn(indexLabels,selected),selector=$(scope+'-index-benchmark');
    input.parentElement.hidden=!available;
    summary.hidden=!available||!input.checked;
    selector.hidden=(summary.hidden||matched)&&!indexComparison.enabled(scope);
    if(summary.hidden)return '';
    const record=load(matched?selected:selector.value),data=record.data,last=bars.at(-1);
    const lastRef=at(data?.rows,last?.time);
    if(!lastRef){summary.textContent=record.pending?'正在读取指数收盘参考…':'该时段没有可用的指数收盘参考';return ''}
    function multiple(time){return points?1:at(data.factors,time)?.[1]}
    const k=matched?multiple(last.time):1;
    if(!k){summary.textContent='缺少指数与 ETF 的同期换算基准';return ''}
    const tip=(j,p)=>data.code+' 近 '+periods[j]+' 次收盘'+edges[j]+'位 · '+number(p)+' 点';
    const side=(p,ref)=>p<=ref?'支撑':'阻力';
    const ref=matched?last.close*k:lastRef[1];
    summary.textContent=data.code+' · 截至 '+new Date(lastRef[0]*1000).toISOString().slice(0,10)+' 收盘 · '+
      periods.map((n,j)=>n+'日'+edges[j]+' '+number(lastRef[j+2])+' 点（'+side(lastRef[j+2],ref)+'）').join('　');
    if(!matched){
      summary.textContent+=' · 按指数参考收盘 '+number(ref)+' 点判断，个股纵轴为美元';
      return '';
    }
    const spans=new Map(),segments=[];
    bars.forEach((b,i)=>{
      const r=at(data.rows,b.time),ratio=multiple(b.time),seen=new Set();
      if(r&&ratio)periods.forEach((n,j)=>{
        const p=r[j+2],v=p/ratio;
        if(v<lo||v>hi||seen.has(p))return;
        seen.add(p);
        const role=side(v,b.close),key=[p,ratio,role].join('/'),prior=spans.get(key);
        if(prior&&prior.i===i-1){prior.i=i;prior.end=x(i)+step/2;return}
        const s={i,start:x(i)-step/2,end:x(i)+step/2,v,role,hint:tip(j,p)+' · '+role+(points?'':' · ETF 对应 $'+number(v))};
        spans.set(key,s);segments.push(s);
      });
    });
    return segments.map(s=>'<g data-index-reference '+tipAttr+'="'+esc(s.hint)+'"><path d="M'+s.start+' '+y(s.v)+'H'+s.end+'" stroke="var(--'+(s.role==='支撑'?'support-medium':'resist-medium')+')" stroke-dasharray="6 3" fill="none"/><path d="M'+s.start+' '+y(s.v)+'H'+s.end+'" stroke="transparent" stroke-width="7"/></g>').join('');
  }
  const snapshots=new Map();
  function controls(scope,code){
    const original=scope==='minute'?'study':'market';
    $(scope+'-index-cross').parentElement.hidden=!code;
    $(original+'-cross').parentElement.hidden=!!code;
    const groups=$(original+'-strengths');
    groups.querySelector('[data-kind="cross"]').hidden=!!code;
    groups.querySelector('[data-kind="index"]').hidden=!code;
    if(!code||!$(scope+'-index-cross').checked)$(scope+'-index-cross-info').hidden=true;
  }
  function structural(scope,code,bar,tf,grades){
    const info=$(scope+'-index-cross-info');
    info.hidden=!code||!$(scope+'-index-cross').checked;
    if(info.hidden)return [];
    if(!info.firstElementChild){
      info.innerHTML='<div data-index-caption></div><details><summary>查看各周期关键位与分级依据</summary><div data-index-zones></div></details>';
    }
    const caption=info.firstElementChild,table=info.querySelector('details');
    if(!bar){caption.textContent='等待指数点数行情';table.hidden=true;return []}
    const etf=indexEtfs[code],key=[code,tf,bar.time].join('/');
    let record=snapshots.get(scope);
    if(record?.key!==key||(!record.pending&&Date.now()>=record.expires)){
      if(record?.timer)clearTimeout(record.timer);
      record={key,pending:true};snapshots.set(scope,record);
      record.timer=setTimeout(async()=>{
        try{
          const params=new URLSearchParams({at:bar.time,tf});
          record.data=await request('/api/index-cross-levels/'+etf+'?'+params,'GET',undefined,40000);
        }catch{record.error='指数跨周期关键位暂时无法读取'}
        finally{
          record.pending=false;record.expires=Date.now()+(record.data?.zones.length?60000:15000);
          if(snapshots.get(scope)===record)document.dispatchEvent(new Event('index-levels-ready'));
        }
      },120);
    }
    table.hidden=!record.data;
    if(!record.data){caption.textContent=record.error||'正在计算周线、日线和小时线的指数关键位…';return []}
    const {zones,as_of,coverage}=record.data,shown=zones.filter(z=>grades.has(crossGrade(z)));
    const details=Object.entries(coverage).map(([tf,n])=>tf+(n>=21?'':n?'（历史不足 21 根）':'（缺少同期数据）'));
    const near=['支撑','阻力'].map(side=>{
      const z=shown.filter(z=>z.side===side&&(side==='支撑'?z.price<=bar.close:z.price>bar.close))
        .sort((a,b)=>Math.abs(a.price-bar.close)-Math.abs(b.price-bar.close))[0];
      return '近'+side+' '+(z?number(z.price)+' 点（'+z.tf+' · '+crossGrade(z)+'）':'—');
    });
    caption.textContent=[code+' · '+details.join(' / '),as_of?'截至 '+timeText(as_of)+' ET':'暂无已确认关键位',...near].join('　');
    const list=info.querySelector('[data-index-zones]');
    const content=shown.map(z=>'<div>'+esc(z.tf+' '+crossGrade(z)+z.side+' · '+number(z.price)+' 点 · 区间 '+number(z.low)+'–'+number(z.high)+
      ' · 主周期独立测试 '+z.touches+' 次 · 来自 '+z.periods.join('、'))+'</div>').join('')||'当前筛选下暂无已确认关键位';
    if(list._content!==content){list.innerHTML=content;list._content=content}
    return shown;
  }
  return {show,at,controls,structural};
})();
