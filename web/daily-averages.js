'use strict';
const dailyAverages=(()=>{
  const periods=[5,20,50,63,126,200,252];
  const colors={5:'var(--muted)',20:'var(--yellow)',50:'var(--blue)',63:'var(--up)',126:'var(--axis)',200:'var(--purple)',252:'var(--down)'};
  // Rows contain session date, high, low, close and open, in trading order.
  function prepare(rows){
    const close=[0],ranges=[0],byDate=new Map();
    rows.forEach(([day,high,low,c],i)=>{
      const prev=rows[i-1]?.[3]??c;
      close.push(close[i]+c);
      ranges.push(ranges[i]+Math.max(high-low,Math.abs(high-prev),Math.abs(low-prev)));
      byDate.set(day,i);
    });
    const mean=(i,n)=>i>=n-1?(close[i+1]-close[i+1-n])/n:null;
    const atr=i=>i>=13?(ranges[i+1]-ranges[i-13])/14:null;
    function before(day){
      let lo=0,hi=rows.length;
      while(lo<hi){const mid=(lo+hi)>>1;if(rows[mid][0]<day)lo=mid+1;else hi=mid}
      return lo-1;
    }
    return {rows,mean,atr,byDate,before};
  }
  function chartCurves(bars,indices,tf,daily,enabled,extended){
    const curves=[];
    if(!daily?.rows.length||tf!=='1D'){
      for(const n of [20,50]){
        const values=indices.map(i=>i<n-1?null:bars.slice(i-n+1,i+1).reduce((sum,b)=>sum+b.close,0)/n);
        curves.push({label:'本周期 MA'+n+(extended?'（含图中扩展时段）':''),color:colors[n],values,scale:true});
      }
    }
    if(daily?.rows.length&&['1D','4h','60m','30m','15m','5m'].includes(tf)){
      const days=indices.map(i=>{
        if(i<0)return -1;
        const day=bars[i].time.slice(0,10);
        return tf==='1D'&&daily.byDate.has(day)?daily.byDate.get(day):daily.before(day);
      });
      for(const n of enabled)curves.push({label:n+' 日均线',color:colors[n],daily:true,
        scale:tf==='1D',values:days.map(i=>daily.mean(i,n))});
    }
    return curves;
  }
  function touch(data,i,n){
    const level=data.mean(i-1,n),atr=data.atr(i-1);
    if(level==null||!atr)return null;
    const [,high,low,c,open]=data.rows[i],prev=data.rows[i-1][3];
    // Allow for floating-point error from the running sum when a price equals the SMA.
    const epsilon=Number.EPSILON*Math.max(1,Math.abs(level))*(i+1)*4;
    if(Math.abs(prev-level)<=epsilon)return null;
    const support=prev>level,side=support?'支撑':'阻力';
    const previous=data.mean(i-6,n);
    const trend=previous==null?'未知':level>previous?'上行':level<previous?'下行':'走平';
    const distance=support?low-level:level-high;
    const approached=support?low<prev:high>prev;
    let group=null;
    if(Number.isFinite(open) && (support?level-open:open-level)>epsilon){
      group='gap';
    }else if(approached && distance>epsilon && distance<=atr){
      group='near';
    }else if(Number.isFinite(open) && approached && low<=level+epsilon && high>=level-epsilon){
      group=Math.abs(c-level)<=epsilon?'equal':c>level?'above':'below';
    }
    const outcomes={gap:'跳空越线',equal:'触线后收在均线上',near:'接近但未触线',
      above:support?'回踩收回':'收盘突破',below:support?'收盘跌破':'反弹受阻'};
    return {side,trend,group,outcome:outcomes[group],level};
  }
  function replay(data,n,side,trend){
    const {rows}=data,start=Math.floor(rows.length*2/3);
    const groups={near:[],below:[],above:[],gap:[],equal:[]};
    let prior='';
    for(let i=1;i<rows.length;i++){
      const t=touch(data,i,n),group=t?.group;
      // A new approach from the other side is a separate test of the level.
      const key=!group?'':(group==='near'||group==='gap'?group:'hit')+t.side;
      if(key&&key!==prior&&i>=start&&t.side===side&&t.trend===trend){
        groups[group].push(i);
      }
      prior=key;
    }
    function stats(indices,h){
      let count=0,wins=0,total=0,worst=0;
      for(const i of indices){
        if(i+h>=rows.length)continue;
        const entry=rows[i][3],ret=100*(rows[i+h][3]/entry-1),dir=side==='支撑'?1:-1;
        let adverse=0;
        for(let j=i+1;j<=i+h;j++)adverse=Math.min(adverse,100*dir*(rows[j][dir===1?2:1]/entry-1));
        count++;total+=ret;wins+=dir*ret>0;worst=Math.min(worst,adverse);
      }
      return {count,wins,win:count?100*wins/count:null,ret:count?total/count:null,worst:count?worst:null};
    }
    return {start:rows[start]?.[0],end:rows.at(-1)?.[0],
      rounds:Object.fromEntries(Object.entries(groups).map(([key,indices])=>[key,indices.length])),
      horizons:[5,20].map(h=>({h,groups:Object.fromEntries(Object.entries(groups).map(([key,indices])=>[key,stats(indices,h)]))}))};
  }
  return {periods,colors,prepare,chartCurves,touch,replay};
})();
