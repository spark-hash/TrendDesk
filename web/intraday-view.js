'use strict';
const intradayView=(()=>{
  const labels={regular:'常规盘',pre:'盘前',post:'盘后',overnight:'夜盘'};
  const span=row=>row.interval||1;
  function watchQuote(code,onPacket){
    const control=new AbortController();
    async function read(){
      let cursor='';
      while(!control.signal.aborted){
        try{
          const url='/api/intraday-quote/'+encodeURIComponent(code)+'?after='+encodeURIComponent(cursor);
          const response=await fetch(url,{cache:'no-store',signal:AbortSignal.any([control.signal,AbortSignal.timeout(12000)])});
          if(!response.ok)throw Error(response.status);
          const packet=await response.json();
          if(control.signal.aborted||packet.symbol!==code)return;
          cursor=packet.cursor;
          onPacket(packet);
        }catch{
          if(control.signal.aborted)return;
          cursor='';onPacket(null);
          await new Promise(resolve=>setTimeout(resolve,2500));
        }
      }
    }
    void read();
    return control;
  }
  const periods={'5m':5,'15m':15,'30m':30,'60m':60,'4h':240};
  const shown=(id,filter)=>id==='regular'||filter==='all'||id===filter;
  const slot=(time,origin,gap)=>{
    const stamp=typeof time==='number'?time:Date.parse(time);
    const closed=gap?Math.max(0,Math.min(stamp,gap.end)-gap.start):0;
    return Math.round((stamp-origin-closed)/60000);
  };
  function includesRegular(view,day){
    return !view||!!day&&view.data?.trade_date===day;
  }
  function compose(regular,view){
    const packet=view?.data,filter=view?.filter||'all';
    const date=packet?.trade_date||regular.at(-1)?.time.slice(0,10);
    const native=regular.filter(b=>b.time.slice(0,10)===date||b.time.slice(0,10)===packet?.previous_chart?.trade_date);
    const ranges=new Map();
    for(const b of native){
      const day=b.time.slice(0,10),stamp=Date.parse(b.time);
      ranges.set(day,{first:ranges.get(day)?.first??stamp,last:stamp});
    }
    const rows=(view?.bars||[]).filter(b=>{
      const range=ranges.get(b.time.slice(0,10)),stamp=Date.parse(b.time);
      return shown(b.session,filter)&&(b.session!=='regular'||!range||stamp+300000<=range.first||stamp>range.last);
    }).map(b=>({...b,interval:5}));
    rows.push(...native.map(b=>({...b})));
    rows.sort((a,b)=>Date.parse(a.time)-Date.parse(b.time));
    const sessions=(view?.sessions||packet?.sessions||[]).filter(s=>shown(s.id,filter));
    if(packet)attachVwap(rows,sessions);
    const priorEnd=Date.parse(packet?.previous_chart?.sessions.at(-1)?.end);
    const nextStart=Date.parse(packet?.sessions[0]?.start);
    const gap=nextStart>priorEnd?{start:priorEnd,end:nextStart}:null;
    const session=sessions[0];
    const first=rows[0]?.time;
    const origin=session?Date.parse(session.start):first?Date.parse(first.slice(0,10)+'T09:30:00'+first.slice(-6)):0;
    return {rows,origin,date,native:ranges.has(date),sessions,gap};
  }
  function attachVwap(rows,sessions){
    const regular=new Map(sessions.filter(s=>s.id==='regular').map(s=>[s.start.slice(0,10),s]));
    let day,expected,complete,estimated,volume,turnover,reference=null;
    for(const b of rows){
      if((b.session||'regular')!=='regular'){
        if(reference)b.vwapReference=reference;
        continue;
      }
      const barDay=b.time.slice(0,10),session=regular.get(barDay);
      if(day!==barDay){
        day=barDay;expected=Date.parse(session?.start);complete=true;estimated=false;
        volume=0;turnover=0;reference=null;
      }
      if(b.complete===false||b.quoteTime)continue;
      const stamp=Date.parse(b.time);
      complete=complete&&stamp===expected&&Number.isFinite(b.volume)&&b.volume>=0;
      expected=stamp+span(b)*60000;
      if(!complete)continue;
      volume+=b.volume;
      turnover+=(b.high+b.low+b.close)/3*b.volume;
      estimated ||= span(b)===5;
      if(volume>0){
        if(!Number.isFinite(b.vwap))b.vwap=turnover/volume;
        b.vwapEstimated=estimated;
        if(expected===Date.parse(session?.end))reference={date:day,value:b.vwap,estimated};
      }
    }
  }
  function candles(regular,view,tf){
    const period=periods[tf],packet=view?.data;
    if(!period||!packet)return regular;
    const map=new Map();
    for(const s of (view.sessions||packet.sessions).filter(s=>shown(s.id,view.filter))){
      const start=Date.parse(s.start),end=Date.parse(s.end),groups=new Map();
      for(const b of view.bars){
        if(b.session!==s.id)continue;
        const t=Date.parse(b.time);
        if(t<start||t>=end)continue;
        const key=start+Math.floor((t-start)/(period*60000))*period*60000;
        if(!groups.has(key))groups.set(key,[]);
        groups.get(key).push(b);
      }
      for(const [startTime,rows] of groups){
        if(!rows.every((b,i)=>Date.parse(b.time)===startTime+i*300000))continue;
        const expectedEnd=Math.min(end,startTime+period*60000);
        const complete=startTime+rows.length*300000===expectedEnd&&rows.at(-1).complete!==false;
        if(!complete&&Date.parse(packet.checked_at)>=expectedEnd+3000)continue;
        map.set(startTime,{...rows[0],high:Math.max(...rows.map(b=>b.high)),low:Math.min(...rows.map(b=>b.low)),
          close:rows.at(-1).close,volume:rows.reduce((n,b)=>n+b.volume,0),complete});
      }
    }
    for(const b of regular){
      if(b.time.slice(0,10)>packet.trade_date)continue;
      const t=Date.parse(b.time),ext=map.get(t);
      if(!ext||b.complete!==false)map.set(t,{...b,session:'regular'});
    }
    return [...map.entries()].sort(([a],[b])=>a-b).map(([,b])=>b);
  }
  function openingRange(rows){
    const bars=rows.filter(b=>(b.session||'regular')==='regular'&&!b.quoteTime&&b.complete!==false&&b.time.slice(11,16)>='09:30'&&b.time.slice(11,16)<'09:45');
    if(!bars.length||bars[0].time.slice(11,16)!=='09:30')return null;
    let end=Date.parse(bars[0].time);
    for(const b of bars){if(Date.parse(b.time)!==end)return null;end+=span(b)*60000}
    if(end-Date.parse(bars[0].time)!==15*60000)return null;
    return {high:Math.max(...bars.map(b=>b.high)),low:Math.min(...bars.map(b=>b.low)),end};
  }
  function pointRows(rows,ratioAt){
    return rows.flatMap(row=>{
      const k=ratioAt(row.time);
      if(!(k>0))return [];
      const copy={...row};
      for(const field of ['open','high','low','close','vwap'])
        if(Number.isFinite(row[field]))copy[field]=row[field]*k;
      return [copy];
    });
  }
  return {compose,candles,pointRows,periods,shown,includesRegular,labels,openingRange,slot,span,watchQuote};
})();
