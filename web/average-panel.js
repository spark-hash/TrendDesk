'use strict';
const dailyStudy=(()=>{
  const {periods,colors,prepare,touch,replay}=dailyAverages;
  const key='td-daily-sma-periods';
  let enabled=new Set([20,50,200]);
  try{const saved=JSON.parse(localStorage.getItem(key));if(Array.isArray(saved))enabled=new Set(periods.filter(n=>saved.includes(n)))}catch{}
  let symbol='',data=null,expected='',busy=false,expires=0,version=0,error='';
  const panels=[];
  function notify(redraw){
    for(const p of panels){p.update();if(redraw&&p.visible())p.draw()}
  }
  async function sync(){
    const next=mode==='live'?selected:'';
    if(symbol!==next){symbol=next;data=null;expected='';error='';expires=0;busy=false;version++}
    notify(false);
    if(!symbol||!stateReachable||busy||Date.now()<expires)return;
    busy=true;const id=version;
    try{
      const result=await request('/api/daily-averages/'+encodeURIComponent(symbol));
      if(id!==version||result.symbol!==symbol)return;
      data=prepare(result.rows);expected=result.expected;error='';
      expires=Date.now()+60000;
    }catch(e){if(id===version){error=e.message;expires=Date.now()+15000}}
    finally{if(id===version){busy=false;notify(true)}}
  }
  function source(model){return !model.index&&mode==='live'&&model.symbol===selected&&symbol===selected?data:null}
  function mount(host,scope,getModel,draw,container){
    if(scope==='extended')return null;
    const box=document.createElement('section');box.className='daily-ma';
    box.innerHTML='<div class="ma-reading"></div><details><summary>日均线设置与历史验证</summary><fieldset><legend>显示的日均线</legend>'+
      periods.map(n=>'<label><input type="checkbox" value="'+n+'">'+n+' 日</label>').join('')+
      '</fieldset><div class="ma-levels"></div><div class="ma-selectors"><label>验证周期 <select data-n>'+periods.map(n=>'<option '+(n===50?'selected':'')+'>'+n+'</option>').join('')+'</select> 日</label>'+
      '<label>从哪侧接近 <select data-side><option>支撑</option><option>阻力</option></select></label><label>触线前均线方向 <select data-trend><option>上行</option><option>下行</option><option>走平</option></select></label></div><div class="ma-replay"></div></details>';
    if(container)container.append(box);else (host.closest('.compare-layout')||host).before(box);
    const reading=box.querySelector('.ma-reading'),levels=box.querySelector('.ma-levels'),report=box.querySelector('.ma-replay'),details=box.querySelector('details');
    const legend=scope==='minute'?null:(host.closest('.compare-layout')||host).parentElement.querySelector('.legend .ma20')?.parentElement;
    let savedData=null,savedOptions='';
    function update(){
      const model=getModel(),d=source(model);
      box.hidden=mode!=='live'||!model.symbol||!!model.index;
      const intraday=['4h','60m','30m','15m','5m'].includes(model.tf);
      if(legend)for(const n of [20,50]){
        const el=legend.querySelector('.ma'+n);
        if(el){el.hidden=!!(d&&model.tf==='1D');el.textContent='━ '+(intraday||model.tf==='1W'||model.tf==='1M'?'本周期 ':'')+'MA'+n}
      }
      if(box.hidden)return;
      for(const input of box.querySelectorAll('input'))input.checked=enabled.has(+input.value);
      if(!d?.rows.length){reading.textContent=error?'日均线读取失败 · '+error:d?'日均线暂无连续收盘数据':'正在读取日均线…';levels.textContent='';report.textContent='';savedData=null;return}
      const i=d.rows.length-1,[day,,,close]=d.rows[i],atr=d.atr(i);
      const item=current(),open=state?.market.open;
      const fresh=stateReachable&&!error&&day===expected&&state?.selected===symbol;
      const live=fresh&&open&&state.connected&&item?.quote_fresh&&Number.isFinite(item.price)&&
        item.quote_time?.slice(0,10)===state.market.et.slice(0,10)&&item.quote_time.slice(11,16)>='09:30'&&Date.now()-Date.parse(item.quote_time)<120000;
      const price=live?item.price:close;
      const values=periods.map(n=>({n,v:d.mean(i,n)}));
      const sorted=values.filter(m=>enabled.has(m.n)&&m.v!=null).sort((a,b)=>Math.abs(a.v-price)-Math.abs(b.v-price));
      const near=sorted[0],status=!fresh||open&&!live?'行情待同步 · 最近收盘':live?'盘中':'最近收盘';
      let message='';
      if(near){
        const gap=near.v-price,inBand=atr&&Math.abs(gap)<=.25*atr;
        let role=gap===0?'均线处':gap>0?'上方压力参考':'下方支撑参考';
        if(live&&inBand){
          const fromAbove=close>=near.v;
          role=gap===0?'暂价在均线上':fromAbove?(gap>0?'暂时跌穿，待收盘':'暂价在线上'):(gap<0?'暂时越过，待收盘':'暂价在线下');
        }
        message=near.n+' 日线 '+number(near.v)+' · '+role+' · 相距 '+number(100*Math.abs(gap)/price)+'%'+(atr?'（'+number(Math.abs(gap)/atr)+' ATR）':'');
        if(live&&inBand)message='位于均线附近 · '+message;
        else if(live&&atr&&Math.abs(gap)<=atr)message='距均线不到 1 ATR · '+message;
        if(!live&&fresh&&!open){const t=touch(d,i,near.n);if(t?.group)message+=' · 当日'+t.outcome+'（前日均线 '+number(t.level)+'）'}
        if(atr){
          const nearby=(model.showLines?model.lines||[]:[]).filter(([name,,a,,b,level])=>a===b&&Math.abs(a-near.v)<=.25*atr&&
            (/^平台/.test(name)||level&&model.strengths?.local.has(level.strength))).map(l=>l[0]);
          const cross=(model.showCross?model.zones||[]:[]).filter(z=>model.strengths?.cross.has(crossGrade(z))&&Math.abs(z.price-near.v)<=.25*atr).map(z=>z.tf+z.side);
          const labels=[...new Set([...nearby,...cross])];if(labels.length)message+=' · 与'+labels.slice(0,2).join('、')+'重合';
        }
      }else message=enabled.size?'所选均线历史不足':'已关闭日均线';
      reading.textContent=status+' · '+message;
      if(!details.open)return;
      levels.innerHTML='<p>截至 '+day+' 美股常规收盘，共 '+d.rows.length+' 个连续交易日。盘中参照上一收盘的日均线，0.25 ATR 内提示距离较近。历史触线按当日实际成交区间判定。</p>'+
        values.map(({n,v})=>'<span style="border-color:'+colors[n]+'">'+n+' 日　'+(v==null?'历史不足':number(v)+(v===price?' · 线上':v<price?' · 下方':' · 上方'))+'</span>').join('');
      const n=+box.querySelector('[data-n]').value,side=box.querySelector('[data-side]').value,trend=box.querySelector('[data-trend]').value;
      const options=[n,side,trend].join('/');
      if(savedData===d&&savedOptions===options)return;
      savedData=d;savedOptions=options;
      const r=replay(d,n,side,trend);
      const format=v=>v==null?'—':number(v,1)+'%';
      const labels={near:'接近但未碰到',below:'触线后收在线下',above:'触线后收在线上',gap:'开盘跳空越线'};
      if(r.rounds.equal)labels.equal='触线后收盘恰好等于均线';
      report.innerHTML='<p>留出时段 '+r.start+' 至 '+r.end+'。按前收判断来向，均线方向与 5 个交易日前比较。向均线靠近至 1 ATR 内、仍未触及算对照。开盘直接越线单列，即使当天回补也归跳空。</p>'+
        '<table><thead><tr><th>收盘后</th><th>分组</th><th>样本</th><th>'+ (side==='支撑'?'收涨率':'收跌率')+'</th><th>平均涨跌</th><th>最深不利波动</th></tr></thead><tbody>'+
        r.horizons.map(({h,groups})=>Object.entries(labels).map(([key,name])=>{
          const s=groups[key];return '<tr><td>'+h+' 日</td><td>'+name+'</td><td>'+s.count+'</td><td>'+format(s.win)+'</td><td>'+format(s.ret)+'</td><td>'+format(s.worst)+'</td></tr>';
        }).join('')).join('')+'</tbody></table>'+
        '<p>最后三分之一日期用于验证。同一方向连续触线按首日收盘分组；改从另一侧测试则另计一轮。接近和跳空分别去重。以事件日收盘为起点，只计走满期限的样本。不同事件的观察期可能重叠。最深不利波动取组内最差一次。</p>';
    }
    box.addEventListener('change',e=>{
      if(e.target.matches('input')){const n=+e.target.value;if(e.target.checked)enabled.add(n);else enabled.delete(n);
        localStorage.setItem(key,JSON.stringify([...enabled]));notify(true)}
      else update();
    });
    details.addEventListener('toggle',update);
    panels.push({update,draw,visible:()=>!!host.clientWidth});
    return update;
  }
  return {source,sync,mount,enabled};
})();
