const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const {compose,candles,pointRows,includesRegular,openingRange,slot}=vm.runInNewContext(fs.readFileSync(require.resolve('../web/intraday-view.js'),'utf8')+';intradayView');
const date='2026-11-27',time=t=>date+'T'+t+':00-05:00';
const bar=(t,session)=>({time:time(t),session,high:103,low:99,close:101,volume:12,complete:true});
const pre=bar('09:25','pre'),night={...bar('20:00','overnight'),time:'2026-11-26T20:00:00-05:00'};
const rth=['09:30','09:35','09:40'].map(t=>bar(t,'regular'));
const view={data:{trade_date:date,sessions:[{id:'overnight',start:night.time},{id:'pre',start:time('04:00')},{id:'regular',start:time('09:30')},{id:'post',start:time('13:00')}]},bars:[night,pre,...rth,bar('13:00','post')],filter:'all'};
const history=compose([],view);
assert(includesRegular(view,date));
assert(includesRegular({...view,filter:'regular'},date));
assert(!includesRegular(view,'2026-11-25'));
assert(!includesRegular({...view,data:null},date));
for(const filter of ['overnight','pre','post'])assert(includesRegular({...view,filter},date));
assert.equal(slot(night.time,history.origin),0);
assert.equal(slot(time('13:00'),history.origin),17*60);
assert.equal(history.rows[4].vwap,101);
const priced=pointRows([{...rth[0],vwap:100},{...night,vwap:null}],t=>t===night.time?null:40);
assert.equal(priced.length,1);
assert.equal(priced[0].close,4040);
assert.equal(priced[0].vwap,4000);
assert.equal(priced[0].volume,12);
assert.equal(rth[0].close,101);
assert.equal(history.rows[0].vwap,undefined);
assert.equal(openingRange(history.rows).end,Date.parse(time('09:45')));
assert.equal(openingRange(history.rows.filter(b=>b.time!==time('09:35'))),null);
const minutes=[bar('09:30'),bar('09:31')];
const mixed=compose(minutes,view);
assert.deepEqual(Array.from(mixed.rows.filter(b=>b.session==='regular'),b=>b.time),[time('09:35'),time('09:40')]);
assert.equal(mixed.rows.filter(b=>!b.session).length,2);
assert.equal(compose(minutes,{...view,bars:[pre],filter:'pre'}).rows.length,3);
assert.equal(compose(minutes,null).origin,Date.parse(time('09:30')));
const slots=[{id:'regular',start:time('09:30'),end:time('13:00')},{id:'post',start:time('13:00'),end:time('17:00')}];
const packet={data:{trade_date:date,checked_at:time('17:01'),sessions:slots},filter:'post',
  bars:[...rth,...['13:00','13:05','13:10'].map(t=>bar(t,'post'))]};
const direct=[{...bar('09:30'),close:104}];
for(const tf of ['5m','15m']){
  const result=candles(direct,packet,tf);
  assert.equal(result[0].close,104);
  const post=result.filter(x=>x.session==='post');
  assert.equal(post.length,tf==='15m'?1:3);
  assert.equal(post[0].time,time('13:00'));
  assert.equal(post[0].volume,tf==='15m'?36:12);
}
assert.equal(candles(direct,packet,'1D'),direct);
assert(!candles(direct,{...packet,bars:packet.bars.filter(x=>x.time!==time('13:05'))},'15m').some(b=>b.session==='post'));
// The full half-day regular session remains visible when Monday's overnight feed starts.
const priorRegular=Array.from({length:42},(_,i)=>{
  const minutes=570+i*5;
  return bar(String(Math.floor(minutes/60)).padStart(2,'0')+':'+String(minutes%60).padStart(2,'0'),'regular');
});
const latest={data:{trade_date:'2026-11-30',previous_chart:{trade_date:date,sessions:slots},
  sessions:[{id:'overnight',start:'2026-11-29T20:00:00-05:00',end:'2026-11-30T04:00:00-05:00'}]},
  sessions:slots,filter:'all',bars:[...priorRegular,bar('13:00','post'),{...night,time:'2026-11-29T20:00:00-05:00'}]};
for(const source of [latest,{...latest,bars:latest.bars.filter(b=>b.time!==time('11:30'))}]){
  const rows=compose([],source).rows;
  const last=rows.at(-1);
  assert.equal(last.vwap,undefined);
  if(source===latest){
    assert.equal(last.vwapReference.value,101);
    assert.equal(last.vwapReference.estimated,true);
    assert.equal(last.vwapReference.date,date);
    assert.equal(rows.at(-2).vwapReference.value,101);
  }else assert.equal(last.vwapReference,undefined);
}
console.log('PASS midnight, early close, regular overlap, prior-day filters, VWAP reset and opening range');
